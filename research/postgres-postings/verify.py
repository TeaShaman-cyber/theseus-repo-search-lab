"""Generate and check deterministic PostgreSQL scorer controls against FTS5."""
import argparse
import json
import math
import random
import sqlite3
import uuid
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

from theseus_repo_search.pg_postings import tokenize_phrases


def prepare(db_path: Path, out: Path, *, extra_controls: Sequence[tuple[list[str], str]] = ()) -> None:
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("CREATE VIRTUAL TABLE temp.control_vocab USING fts5vocab(main,sources_fts,row)")
        db.execute("CREATE VIRTUAL TABLE temp.control_inst USING fts5vocab(main,sources_fts,instance)")
        terms = list(db.execute("SELECT term,doc,cnt FROM temp.control_vocab ORDER BY doc DESC,term"))
        controls = [([r[0]], "OR") for r in terms[:5]]
        controls += [([q], "OR") for q in (
            "amortizedCost", "potential", "heap", "insertion_sort", "ℕ", "ℝ",
            "ζ", "zzzz_no_hit_401", "binary_search", "red_black",
        )]
        rng = random.Random(401)
        pool = [r[0] for r in terms if 10 <= r[1] <= 250 and all(
            c.isalnum() or c == "_" for c in r[0]
        )]
        if len(pool) >= 2:
            controls += [([a,b],op) for a,b in (rng.sample(pool,2) for _ in range(10))
                         for op in ("OR","AND")]
        controls += [([r[0],r[0]],"OR") for r in terms[5:8]]
        overflow = db.execute(
            "SELECT term,count(*) AS n FROM temp.control_inst GROUP BY term,doc,col "
            "HAVING n>256 ORDER BY n DESC,term LIMIT 5"
        ).fetchall()
        controls += [([term],"OR") for term,_ in overflow]
        controls.extend(extra_controls)
        baseline = []
        for ts, op in controls:
            query = (" " + op + " ").join('"' + term.replace('"','""') + '"' for term in ts)
            rows = db.execute(
                "SELECT s.id,bm25(sources_fts) FROM sources_fts JOIN sources s "
                "ON s.rowid=sources_fts.rowid WHERE sources_fts MATCH ? "
                "ORDER BY 2,s.source_path,s.source_start_line,s.id LIMIT 20",(query,)
            ).fetchall()
            count = db.execute("SELECT count(*) FROM sources_fts WHERE sources_fts MATCH ?",(query,)).fetchone()[0]
            baseline.append({"terms":ts,"op":op,"phrases":tokenize_phrases(db,ts),"rows":rows,"count":count})
    for filename in ("baseline.json", "query.sql", "query.out"):
        path = out / filename
        if path.exists() or path.is_symlink():
            raise FileExistsError("use a fresh private verification directory")
    run_id = uuid.uuid4().hex
    (out/"baseline.json").write_text(
        json.dumps({"run_id": run_id, "controls": baseline},ensure_ascii=False),encoding="utf-8")

    commands = ["\\set ON_ERROR_STOP on","\\pset format unaligned","\\pset tuples_only on","\\timing on",
                "SET statement_timeout='15s';", "\\echo RUN "+run_id]
    for i,c in enumerate(baseline):
        commands += [f"\\echo CASE {i}",
                     "\\set phrases_hex "+json.dumps(c["phrases"],ensure_ascii=False).encode().hex(),
                     "\\set mode "+c["op"],"\\i scorer.sql"]
    (out/"query.sql").write_text("\n".join(commands)+"\n",encoding="utf-8")


def compare_case(expected: dict[str, Any], actual: dict[str, Any], index: int) -> float:
    ref, got = expected["rows"], actual["rows"]
    if actual["count"] != expected["count"] or [r[0] for r in got] != [r[0] for r in ref]:
        raise ValueError(f"search membership/order mismatch in control {index}")
    errors = []
    for a, b in zip(got, ref, strict=True):
        if not math.isclose(a[1], b[1], rel_tol=1e-12, abs_tol=1e-13):
            raise ValueError(f"score mismatch in control {index}")
        errors.append(abs(a[1] - b[1]))
    return max(errors, default=0.0)


def verify(out: Path) -> dict[str, object]:
    receipt = json.loads((out/"baseline.json").read_text(encoding="utf-8"))
    base = receipt["controls"]
    lines = (out/"query.out").read_text(encoding="utf-8").splitlines()
    if [line for line in lines if line.startswith("RUN ")] != ["RUN "+receipt["run_id"]]:
        raise ValueError("verification run identity mismatch")
    results: list[dict[str, object]] = []
    for i,line in enumerate(lines):
        if not line.startswith("CASE "):
            continue
        index = int(line.split()[1])
        if index != len(results):
            raise ValueError("unexpected control sequence")
        expected = base[index]
        actual = json.loads(lines[i+1])
        error = compare_case(expected, actual, index)
        results.append({"case":index,"terms":expected["terms"],"op":expected["op"],
                        "count":actual["count"],"max_abs_error":error,
                        "timing":lines[i+2]})
    if len(results) != len(base):
        raise ValueError("incomplete controls")
    return {"run_id":receipt["run_id"],"controls":len(results),"results":results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command",required=True)
    sub.add_parser("prepare")

    sub.add_parser("verify")

    args = parser.parse_args()
    if args.command == "prepare":
        prepare(Path("split/search.sqlite"),Path("."))
    else:
        print(json.dumps(verify(Path(".")),ensure_ascii=False))
