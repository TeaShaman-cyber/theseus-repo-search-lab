"""Verify and recover an exact native producer checkpoint, without Lean."""
from __future__ import annotations

import argparse
import ctypes
import errno
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING
from zipfile import ZipFile

from theseus_repo_search.json_contract import strict_json_loads

if TYPE_CHECKING:
    from scripts.native_shard_plan import read_plan
elif __package__:
    from .native_shard_plan import read_plan
else:
    from native_shard_plan import read_plan

MAX_BYTES = 100_000_000
MAX_RAW_BYTES = 256_000_000
COPY_CHUNK_BYTES = 1024 * 1024
MEMBERS = {
    "raw-depgraph.json": "raw_sha256",
    "raw-depgraph-receipt.json": "receipt_sha256",
}


def _validate_pins(data, *, candidate: bool):
    fields = {"schema", "plan", "producer_head", "run_id", "artifact_id",
              "archive_sha256", "raw_sha256", "receipt_sha256"}
    schema = "theseus.native-checkpoint-candidate.v1" if candidate else "theseus.native-checkpoint-recovery.v1"
    if not candidate:
        fields.add("artifact_identity")
    if not isinstance(data, dict) or set(data) != fields or data["schema"] != schema:
        raise ValueError("invalid recovery schema")
    for key in ("run_id", "artifact_id"):
        if type(data[key]) is not int or data[key] < 1:
            raise ValueError(f"invalid {key}")
    digests = ("producer_head", "archive_sha256", "raw_sha256", "receipt_sha256")
    for key in digests if candidate else (*digests, "artifact_identity"):
        length = 40 if key == "producer_head" else 64
        if not isinstance(data[key], str) or not re.fullmatch(rf"[0-9a-f]{{{length}}}", data[key]):
            raise ValueError(f"invalid {key}")
    if not isinstance(data["plan"], str):
        raise TypeError("invalid recovery plan path")
    return data


def validate_recovery_pins(data):
    return _validate_pins(data, candidate=False)


def read_recovery(data, root: Path, *, candidate: bool = False):
    root = root.resolve()
    data = _validate_pins(data, candidate=candidate)
    plan = read_plan(root / data["plan"], root)
    if not plan.complete_scope:
        raise ValueError("partial checkpoint is not consumable")
    return {**data, "source_id": plan.source.source_id,
            "source_descriptor": plan.descriptor.relative_to(root).as_posix(),
            "runner_config": plan.runner_path.relative_to(root).as_posix(),
            "source_repo": plan.source.source_repo, "source_commit": plan.source.source_commit,
            "source_subdir": plan.source.source_subdir}


def _publish_directory(staged: Path, out: Path) -> None:
    """Publish on the Linux recovery runtime without replacing any destination."""
    # Path.rename permits replacing an empty directory on Unix. The Linux
    # no-replace primitive closes that race even with independent writers.
    renameat2 = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if renameat2 is None:
        raise OSError(errno.ENOSYS, "atomic no-replace directory publication unavailable")
    renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                          ctypes.c_char_p, ctypes.c_uint]
    renameat2.restype = ctypes.c_int
    at_fdcwd = -100
    rename_noreplace = 1
    if renameat2(at_fdcwd, os.fsencode(staged), at_fdcwd, os.fsencode(out), rename_noreplace) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(out))


def verify_checkpoint(archive: Path, pins, out: Path) -> None:
    if archive.stat().st_size > MAX_BYTES:
        raise ValueError("checkpoint archive size exceeds bound")
    with archive.open("rb") as source:
        archive_digest = hashlib.file_digest(source, "sha256").hexdigest()
    if archive_digest != pins["archive_sha256"]:
        raise ValueError("checkpoint archive digest mismatch")
    limits = {"raw-depgraph.json": MAX_RAW_BYTES,
              "raw-depgraph-receipt.json": MAX_BYTES}
    if out.exists():
        raise FileExistsError(out)
    with ZipFile(archive) as z:
        entries = z.infolist()
        if len(entries) != len(MEMBERS) or {i.filename for i in entries} != set(MEMBERS):
            raise ValueError("checkpoint member inventory mismatch")
        if any(i.file_size > limits[i.filename] or i.is_dir() for i in entries):
            raise ValueError("checkpoint member size exceeds bound")
        # Do not expose a partial checkpoint, even if the second hash fails.
        with tempfile.TemporaryDirectory(prefix=".checkpoint-", dir=out.parent) as temp:
            staged = Path(temp) / "raw"
            staged.mkdir()
            for entry in entries:
                name = entry.filename
                digest = hashlib.sha256()
                size = 0
                with z.open(entry) as source, (staged / name).open("wb") as target:
                    while chunk := source.read(COPY_CHUNK_BYTES):
                        size += len(chunk)
                        if size > limits[name]:
                            raise ValueError("checkpoint member size exceeds bound")
                        digest.update(chunk)
                        target.write(chunk)
                if size != entry.file_size or digest.hexdigest() != pins[MEMBERS[name]]:
                    raise ValueError(f"checkpoint member digest mismatch: {name}")
            if out.exists():
                raise FileExistsError(out)
            _publish_directory(staged, out)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--extract", action="store_true")
    p.add_argument("--candidate", action="store_true", help="qualification only, not acceptance")
    args = p.parse_args()
    root = Path.cwd()
    pins = read_recovery(strict_json_loads(sys.stdin.read()), root, candidate=args.candidate)
    if args.extract:
        workspace = root / "_recovery"
        verify_checkpoint(workspace / "checkpoint.zip", pins, workspace / "raw")
    else:
        print(json.dumps(pins, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
