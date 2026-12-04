"""Explicit local search snapshots; no backend reads during continuation."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from .errors import RepoSearchError
from .json_contract import strict_json_loads

SCHEMA = "theseus.repo-search.snapshot.v1"
MAX_BYTES = 32 * 1024 * 1024
MAX_CANDIDATES = 10000
CURSOR = re.compile(r"v1\.([a-f0-9]{64})\.([1-9][0-9]{0,4})")


def _encode(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def _invalid(message: str) -> RepoSearchError:
    return RepoSearchError("BLOCKED_SEARCH_SNAPSHOT", message)


def _validate(payload: Any, page_size: Any) -> None:
    if type(page_size) is not int or not 1 <= page_size <= 50:
        raise _invalid("page size must be 1..50")
    if not isinstance(payload, dict) or not isinstance(payload.get("hits"), list):
        raise _invalid("invalid snapshot payload")
    hits = payload["hits"]
    if len(hits) > MAX_CANDIDATES or any(not isinstance(h, dict) for h in hits):
        raise _invalid("invalid snapshot roster")
    if "pagination" in payload:
        raise _invalid("snapshot must contain the complete unpaged roster")
    if "groups" in payload or "grouping" in payload:
        _validate_groups(payload, hits)


def _validate_groups(payload: dict[str, Any], hits: list[dict[str, Any]]) -> None:
    groups = payload.get("groups")
    if not isinstance(groups, list) or not isinstance(payload.get("grouping"), dict) or len(groups) != len(hits):
        raise _invalid("invalid grouped snapshot")
    for hit, group in zip(hits, groups, strict=True):
        if (not isinstance(group, dict) or not isinstance(group.get("occurrences"), list)
                or group.get("occurrence_count") != len(group["occurrences"])
                or not group["occurrences"]
                or group.get("representative_candidate_id") != hit.get("candidate_id")):
            raise _invalid("invalid group occurrence roster")


def _page(payload: dict[str, Any], size: int, digest: str, offset: int) -> dict[str, Any]:
    total = len(payload["hits"])
    end = min(offset + size, total)
    result = {**payload, "hits": payload["hits"][offset:end]}
    if "groups" in payload:
        groups = payload["groups"][offset:end]
        result["groups"] = groups
        result["grouping"] = {**payload["grouping"], "returned_group_count": len(groups),
                              "returned_occurrence_count": sum(g["occurrence_count"] for g in groups)}
    result["pagination"] = {
        "snapshot_sha256": digest, "page_size": size, "offset": offset,
        "returned": end - offset, "total": total, "exhausted": end == total,
        "coverage": "bounded_candidates_only", "current_availability": "NOT_RECHECKED",
        "next_cursor": None if end == total else f"v1.{digest}.{end}",
    }
    return result


def create_snapshot(path: Path, payload: dict[str, Any], page_size: int) -> dict[str, Any]:
    _validate(payload, page_size)
    body = {"schema": SCHEMA, "page_size": page_size, "payload": payload}
    try:
        digest = hashlib.sha256(_encode(body)).hexdigest()
        raw = _encode({**body, "sha256": digest})
    except (TypeError, ValueError, UnicodeError) as exc:
        raise _invalid("snapshot is not strict JSON") from exc
    if len(raw) > MAX_BYTES:
        raise _invalid("snapshot exceeds 32 MiB; narrow source or candidate budget")
    # Publish a complete file atomically, never overwrite a prior result.
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".repo-search-", delete=True) as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
            os.link(f.name, path)
    except OSError as exc:
        raise _invalid("cannot create new snapshot file") from exc
    return _page(payload, page_size, digest, 0)


def read_page(path: Path, cursor: str | None = None) -> dict[str, Any]:
    try:
        with path.open("rb") as f:
            raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise _invalid("snapshot exceeds 32 MiB")
        document = strict_json_loads(raw.decode())
        if not isinstance(document, dict) or set(document) != {"schema", "page_size", "payload", "sha256"}:
            raise _invalid("invalid snapshot envelope")
        digest = document.pop("sha256")
        if document["schema"] != SCHEMA or hashlib.sha256(_encode(document)).hexdigest() != digest:
            raise _invalid("snapshot identity mismatch")
        payload, size = document["payload"], document["page_size"]
        _validate(payload, size)
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise _invalid("cannot read valid snapshot") from exc
    offset = 0
    if cursor is not None:
        match = CURSOR.fullmatch(cursor)
        if match is None or match[1] != digest:
            raise _invalid("cursor does not identify this snapshot")
        offset = int(match[2])
        if offset % size or offset >= len(payload["hits"]):
            raise _invalid("cursor position outside snapshot")
    return _page(payload, size, digest, offset)
