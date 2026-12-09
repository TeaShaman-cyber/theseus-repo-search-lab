"""Research-only exporter of an exact accepted split into private CSV staging."""
import csv
import json
import re
import sqlite3
import tempfile
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

from theseus_repo_search.accepted_catalog import AcceptedCorpus, load_accepted_catalog
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.pg_postings import extract_postings, verify_exact_split
from theseus_repo_search.projection import _validate_projection_provenance

NULL = "\\N"


def write_rows(path: Path, rows: Iterable[Iterable[object]]) -> None:
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        for row in rows:
            values = tuple(row)
            if any(isinstance(v, str) and (v == NULL or "\0" in v) for v in values):
                raise ValueError("unrepresentable CSV field")
            writer.writerow([NULL if v is None else v for v in values])


def export(repository: Path, source_id: str, split: Path, out: Path) -> dict[str, object]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", source_id):
        raise ValueError("invalid source identifier")
    cat = load_accepted_catalog(repository / "producer/accepted-corpora.json")
    item = next((i for i in cat.corpora if i.source_id == source_id), None)
    if item is None:
        raise ValueError("unknown accepted corpus")
    coverage = strict_json_loads((repository / "producer/coverage" / (item.source_id + ".json")).read_text(encoding="utf-8"))
    if not isinstance(coverage, dict) or not isinstance(coverage.get("split_evidence"), dict):
        raise TypeError("invalid coverage receipt")
    receipt = coverage["split_evidence"].get("split")
    if not isinstance(receipt, dict):
        raise TypeError("invalid split receipt")
    return _export_verified(item, split, out, receipt)


def _export_verified(item: AcceptedCorpus, split: Path, out: Path,
                     receipt: dict[str, object]) -> dict[str, object]:
    """Receipt must come from trusted coverage or the canonical split builder."""
    verify_exact_split(item, split, receipt)
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    with tempfile.TemporaryDirectory(prefix=".pg-postings-", dir=out.parent) as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir(mode=0o700)
        with closing(sqlite3.connect((split / "search.sqlite").resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("BEGIN")
            meta = dict(db.execute("SELECT key,value FROM meta"))
            if meta.get("artifact_identity") != item.artifact_identity:
                raise ValueError("artifact identity mismatch")
            schema = _validate_projection_provenance(db, meta).artifact_schema
            if schema == "theseus.repo-index.v2":
                node_sql = "SELECT id,name,kind,module,source_path,source_start_line,source_end_line,source_revision FROM nodes ORDER BY id"
                source_sql = "SELECT rowid,id,source_revision,source_path,source_start_line,source_end_line,declaration_hint,text,content_sha256 FROM sources ORDER BY rowid"
            elif schema == "theseus.repo-index.v1":
                node_sql = "SELECT id,name,kind,module,source_path,source_start_line,source_end_line,source_commit FROM nodes ORDER BY id"
                source_sql = "SELECT rowid,id,source_commit,source_path,source_start_line,source_end_line,declaration_hint,text,content_sha256 FROM sources ORDER BY rowid"
            else:
                raise ValueError("unsupported source schema")
            meta["split_projection_sha256"] = item.split_projection_sha256
            write_rows(stage / "meta.csv", sorted(meta.items()))
            write_rows(stage / "nodes.csv", db.execute(node_sql))
            write_rows(stage / "sources.csv", db.execute(source_sql))
            postings, lengths = extract_postings(db)
            write_rows(stage / "postings.csv", ((t,d,f,"{"+",".join(map(str,p))+"}") for t,d,f,p in postings))
            write_rows(stage / "lengths.csv", sorted(lengths.items()))
        report: dict[str, object] = {"source_id": item.source_id, "artifact_identity": item.artifact_identity,
                  "split_pin": item.split_projection_sha256, "documents": len(lengths),
                  "tokens": sum(lengths.values()), "bytes": sum(p.stat().st_size for p in stage.glob("*.csv"))}
        (stage / "manifest.json").write_text(json.dumps(report, sort_keys=True) + "\n", encoding="utf-8")
        if out.exists() or out.is_symlink():
            raise FileExistsError(out)
        stage.rename(out)
    return report


if __name__ == "__main__":
    # All paths fixed relative to a private, quiescent caller-owned workspace.
    source_id = Path("source-id.txt").read_text(encoding="utf-8").strip()
    print(json.dumps(export(Path(__file__).resolve().parents[2], source_id,
                            Path("split"), Path("stage"))))
