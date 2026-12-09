"""Transfer only the verified public corpus stage, not connection authority."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from materialize import stage_manifest
from psycopg import Connection

from theseus_repo_search.accepted_catalog import AcceptedCorpus
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.pg_generation import TABLES, generation_id

FILES = tuple(name + ".csv" for name in TABLES)


def _sha(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError("delivery requires regular files")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def export_delivery(work: Path, receipt: dict[str, Any], out: Path) -> None:
    """Only invoked after the hosted accepted corpus checks have passed."""
    out.mkdir()
    stage = out / "stage"
    stage.mkdir()
    for name in FILES:
        shutil.copyfile(work / "stage" / name, stage / name)
    baseline = out / "baseline.json"
    shutil.copyfile(work / "baseline.json", baseline)
    (out / "receipt.json").write_text(json.dumps({
        **receipt, "baseline_sha256": _sha(baseline)
    }, sort_keys=True) + "\n", encoding="utf-8")


def verify_delivery(directory: Path, item: AcceptedCorpus, expected_revision: str,
                    expected_generation: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Bind the delivered bytes to trusted exact-run and generation expectations."""
    stage = directory / "stage"
    if (directory.is_symlink() or stage.is_symlink()
            or {p.name for p in directory.iterdir()} != {"stage", "baseline.json", "receipt.json"}
            or {p.name for p in stage.iterdir()} != set(FILES)):
        raise ValueError("unexpected delivery inventory")
    _sha(directory / "receipt.json")
    receipt = strict_json_loads((directory / "receipt.json").read_text(encoding="utf-8"))
    baseline = strict_json_loads((directory / "baseline.json").read_text(encoding="utf-8"))
    manifest = stage_manifest(stage, item)
    if (not isinstance(receipt, dict) or not isinstance(baseline, dict)
            or receipt.get("git_revision") != expected_revision
            or receipt.get("generation_id") != expected_generation
            or generation_id(manifest) != expected_generation
            or receipt.get("manifest") != manifest
            or receipt.get("status") != "VERIFIED"
            or receipt.get("rollback_verified") is not True
            or receipt.get("replay_verified") is not True
            or receipt.get("baseline_sha256") != _sha(directory / "baseline.json")
            or not isinstance(baseline.get("controls"), list)
            or not baseline["controls"]
            or receipt.get("search", {}).get("controls") != len(baseline["controls"])):
        raise ValueError("delivery identity or baseline mismatch")
    return receipt, baseline


def apply_delivery(conn: Connection[Any], directory: Path, item: AcceptedCorpus,
                   expected_revision: str, expected_generation: str) -> dict[str, object]:
    from materialize import materialize

    receipt, baseline = verify_delivery(directory, item, expected_revision, expected_generation)
    observed = materialize(conn, directory / "stage", item, baseline)
    if (observed["generation_id"] != expected_generation
            or observed["manifest"] != receipt["manifest"]
            or observed["rows"] != receipt["rows"]):
        raise ValueError("materialized delivery receipt differs")
    return observed
