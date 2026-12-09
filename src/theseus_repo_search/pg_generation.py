"""Content-addressed, provider-neutral PostgreSQL projection identity."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path

TABLES = ("meta", "nodes", "sources", "lengths", "postings")
_HEX = re.compile(r"[0-9a-f]{64}")
_PROFILE = "repo-search-postings-generation-v1"


def build_manifest(stage: Path, *, source_id: str, artifact_identity: str,
                   split_pin: str, layout_sha256: str) -> dict[str, object]:
    """Hash a caller-owned quiescent export, not arbitrary corpus authority."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", source_id) or any(
        _HEX.fullmatch(v) is None for v in (artifact_identity, split_pin, layout_sha256)
    ):
        raise ValueError("invalid generation identity")
    files: dict[str, dict[str, object]] = {}
    for table in TABLES:
        name = table + ".csv"
        path = stage / name
        if not path.is_file() or path.is_symlink():
            raise ValueError("invalid stage file")
        with path.open("rb") as stream:
            files[name] = {"sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
                           "bytes": path.stat().st_size}
    return {"profile": _PROFILE, "source_id": source_id, "artifact_identity": artifact_identity,
            "split_pin": split_pin, "layout_sha256": layout_sha256, "files": files}


def generation_id(manifest: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def generation_schema(identity: str) -> str:
    """Full 256-bit identity, encoded without identifier truncation."""
    if not _HEX.fullmatch(identity):
        raise ValueError("invalid generation identity")
    return "rs_pg_" + base64.b32encode(bytes.fromhex(identity)).decode("ascii").lower().rstrip("=")
