"""Verify and recover an exact native producer checkpoint, without Lean."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile

from scripts.native_shard_plan import read_plan
from theseus_repo_search.json_contract import strict_json_loads

MAX_BYTES = 100_000_000
MEMBERS = {
    "raw-depgraph.json": "raw_sha256",
    "raw-depgraph-receipt.json": "receipt_sha256",
}


def read_recovery(path: Path, root: Path):
    root = root.resolve()
    relative = path.absolute().relative_to(root).as_posix()
    if not re.fullmatch(r"producer/pilots/[A-Za-z0-9_-]+[.]json", relative) or path.resolve() != path.absolute():
        raise ValueError("invalid versioned recovery path")
    data = strict_json_loads(path.read_text())
    fields = {"schema", "plan", "producer_head", "run_id", "artifact_id",
              "archive_sha256", "raw_sha256", "receipt_sha256", "artifact_identity"}
    if not isinstance(data, dict) or set(data) != fields or data["schema"] != "theseus.native-checkpoint-recovery.v1":
        raise ValueError("invalid recovery schema")
    for key in ("run_id", "artifact_id"):
        if type(data[key]) is not int or data[key] < 1:
            raise ValueError(f"invalid {key}")
    for key in ("producer_head", "archive_sha256", "raw_sha256", "receipt_sha256", "artifact_identity"):
        length = 40 if key == "producer_head" else 64
        if not isinstance(data[key], str) or not re.fullmatch(r"[0-9a-f]{%d}" % length, data[key]):
            raise ValueError(f"invalid {key}")
    if not isinstance(data["plan"], str):
        raise ValueError("invalid recovery plan path")
    plan = read_plan(root / data["plan"], root)
    if not plan.complete_scope:
        raise ValueError("partial checkpoint is not consumable")
    return {**data, "source_id": plan.source.source_id,
            "source_descriptor": plan.descriptor.relative_to(root).as_posix(),
            "runner_config": plan.runner_path.relative_to(root).as_posix(),
            "source_repo": plan.source.source_repo, "source_commit": plan.source.source_commit,
            "source_subdir": plan.source.source_subdir}


def verify_checkpoint(archive: Path, pins, out: Path) -> None:
    if archive.stat().st_size > MAX_BYTES:
        raise ValueError("checkpoint archive size exceeds bound")
    if hashlib.sha256(archive.read_bytes()).hexdigest() != pins["archive_sha256"]:
        raise ValueError("checkpoint archive digest mismatch")
    with ZipFile(archive) as z:
        entries = z.infolist()
        if len(entries) != len(MEMBERS) or {i.filename for i in entries} != set(MEMBERS):
            raise ValueError("checkpoint member inventory mismatch")
        if any(i.file_size > MAX_BYTES or i.is_dir() for i in entries):
            raise ValueError("checkpoint member size exceeds bound")
        members = {name: z.read(name) for name in MEMBERS}
    for name, body in members.items():
        if hashlib.sha256(body).hexdigest() != pins[MEMBERS[name]]:
            raise ValueError(f"checkpoint member digest mismatch: {name}")
    out.mkdir()
    for name, body in members.items():
        (out / name).write_bytes(body)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--recovery", type=Path, required=True)
    p.add_argument("--archive", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    pins = read_recovery(a.recovery, Path.cwd())
    if a.archive is None and a.out is None:
        print(json.dumps(pins, sort_keys=True))
    elif a.archive is not None and a.out is not None:
        verify_checkpoint(a.archive, pins, a.out)
    else:
        p.error("--archive and --out must be provided together")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
