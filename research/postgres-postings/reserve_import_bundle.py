"""Import a verified Actions delivery one accepted stage at a time on GCE."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from block_readback import COLUMNS
from reserve_materialize import DISK_HEADROOM

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.json_contract import strict_json_loads

GROUP = re.compile(r"reserve-stage-[0-9]+-[0-9]+-([a-z0-9][a-z0-9_-]*)")
FILES = {"reserve-stage.tar.gz", "reserve-stage.sha256"}
INNER = {"baseline.json", "receipt.json", "stage/manifest.json"} | {
    f"stage/{table}.csv" for table in COLUMNS
}
HERE = Path(__file__).resolve().parent


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def bundle_stages(tar: tarfile.TarFile) -> dict[str, dict[str, tarfile.TarInfo]]:
    stages: dict[str, dict[str, tarfile.TarInfo]] = {}
    groups: dict[str, str] = {}
    for member in tar.getmembers():
        name = member.name.removeprefix("./")
        if member.isdir() and name in (".", ""):
            continue
        group, _, filename = name.partition("/")
        match = GROUP.fullmatch(group)
        if match is None:
            raise ValueError("unexpected bundle member")
        source = match[1]
        if source in groups and groups[source] != group:
            raise ValueError("duplicate source in delivery")
        groups[source] = group
        if member.isdir() and not filename:
            continue
        entries = stages.setdefault(source, {})
        if not member.isfile() or filename not in FILES or filename in entries:
            raise ValueError("unexpected or repeated stage file")
        entries[filename] = member
    if not stages or set(groups) != set(stages) or any(set(x) != FILES for x in stages.values()):
        raise ValueError("incomplete delivery")
    return stages


def extract_stage(tar: tarfile.TarFile, entries: dict[str, tarfile.TarInfo], work: Path) -> Path:
    checksum = entries["reserve-stage.sha256"]
    if checksum.size > 128:
        raise ValueError("invalid stage checksum size")
    checksum_stream = tar.extractfile(checksum)
    if checksum_stream is None:
        raise ValueError("missing checksum stream")
    with checksum_stream as stream:
        content = stream.read().decode("ascii")
    match = re.fullmatch(r"([a-f0-9]{64})  reserve-stage\.tar\.gz\n", content)
    if match is None:
        raise ValueError("invalid stage checksum")
    archive = work / "reserve-stage.tar.gz"
    archive_stream = tar.extractfile(entries[archive.name])
    if archive_stream is None:
        raise ValueError("missing archive stream")
    with archive_stream as stream, archive.open("xb") as out:
        shutil.copyfileobj(stream, out)
    if digest(archive) != match[1]:
        raise ValueError("stage checksum mismatch")
    return archive


def unpack_stage(archive: Path, work: Path) -> None:
    with tarfile.open(archive, "r:gz") as tar:
        seen: set[str] = set()
        total = 0
        for member in tar.getmembers():
            if member.isdir() and member.name == "stage":
                continue
            if not member.isfile() or member.name not in INNER or member.name in seen:
                raise ValueError("unexpected inner stage file")
            seen.add(member.name)
            total += member.size
        if seen != INNER:
            raise ValueError("incomplete stage archive")
        if shutil.disk_usage(work).free < DISK_HEADROOM + total:
            raise ValueError("insufficient space to unpack stage")
        tar.extractall(work, filter="data")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("--prepare-revision", required=True, action="append")
    parser.add_argument("--only", action="append")
    parser.add_argument("--expect-count", type=int, required=True)
    args = parser.parse_args()
    if any(re.fullmatch(r"[a-f0-9]{40}", x) is None for x in args.prepare_revision):
        raise ValueError("invalid trusted preparation revision")
    if digest(args.bundle) != args.sha256:
        raise ValueError("delivery checksum mismatch")
    catalog = load_accepted_catalog(HERE.parents[1] / "producer/accepted-corpora.json")
    accepted = {item.source_id for item in catalog.corpora}
    with tarfile.open(args.bundle, "r:") as tar:
        stages = bundle_stages(tar)
        if len(stages) != args.expect_count or not set(stages) <= accepted:
            raise ValueError("delivery inventory differs from accepted scope")
        sources = args.only or list(stages)
        if len(sources) != len(set(sources)) or not set(sources) <= set(stages):
            raise ValueError("invalid selected source list")
        # Give the known unavailable compact corpus first priority.
        if not args.only:
            sources = sorted(sources, key=lambda source: (source != "poincare-proof-endpoints", source))
        for source in sources:
            print(json.dumps({"source_id": source, "status": "STARTED"}), flush=True)
            with tempfile.TemporaryDirectory(prefix="reserve-stage-", dir=args.bundle.parent) as tmp:
                work = Path(tmp)
                archive = extract_stage(tar, stages[source], work)
                unpack_stage(archive, work)
                receipt = strict_json_loads((work / "receipt.json").read_text())
                if not isinstance(receipt, dict):
                    raise TypeError("invalid preparation receipt")
                revision = receipt.get("revision")
                if not isinstance(revision, str) or revision not in args.prepare_revision:
                    raise ValueError("unapproved preparation revision")
                subprocess.run([sys.executable, "-B", str(HERE / "reserve_materialize.py"),
                                str(work), source, revision], check=True)
        print(json.dumps({"status": "COMPLETE", "sources": len(sources)}), flush=True)


if __name__ == "__main__":
    main()
