"""Explicit, inactive intake candidate; never modifies the serving catalog."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
    accepted_catalog_sha256,
    corpus_payload,
    load_accepted_catalog,
    parse_accepted_catalog,
)
from .json_contract import strict_json_loads

SCHEMA = "theseus.repo-search.intake-candidate.v1"
_FIELDS = {"schema", "base_catalog_sha256", "replaces_artifact_identity", "shard_id", "corpus"}
_SOURCE = re.compile(r"[a-z0-9][a-z0-9_-]*")
_ASSET = re.compile(r"[A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class IntakeCandidate:
    item: AcceptedCorpus
    catalog: AcceptedCatalog
    shard_id: str
    base_catalog_sha256: str


def load_intake_candidate(root: Path, source_id: str) -> IntakeCandidate:
    """Resolve one reviewed candidate against the exact active catalog snapshot."""
    if not _SOURCE.fullmatch(source_id):
        raise ValueError("invalid candidate source ID")
    root = root.resolve()
    path = root / "producer/intake-candidates" / (source_id + ".json")
    if path.resolve() != path or not path.is_file():
        raise ValueError("candidate must be a regular repository file")
    payload = strict_json_loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or set(payload) != _FIELDS or payload["schema"] != SCHEMA:
        raise ValueError("invalid candidate schema")
    active = load_accepted_catalog(root / "producer/accepted-corpora.json")
    base_digest = accepted_catalog_sha256(active)
    if payload["base_catalog_sha256"] != base_digest:
        raise ValueError("candidate base catalog changed")
    predecessor = next((item for item in active.corpora if item.source_id == source_id), None)
    if payload["replaces_artifact_identity"] != (predecessor.artifact_identity if predecessor else None):
        raise ValueError("candidate predecessor mismatch")
    shard = payload["shard_id"]
    # The dedicated Poincare capacity exception is not a general intake route.
    if not isinstance(shard, str) or not re.fullmatch(r"0[1-9]", shard):
        raise ValueError("candidate requires an ordinary configured shard")
    row = payload["corpus"]
    if not isinstance(row, dict) or row.get("source_id") != source_id:
        raise ValueError("candidate source mismatch")
    rows = [row if item.source_id == source_id else corpus_payload(item) for item in active.corpora]
    if predecessor is None:
        rows.append(row)
    catalog = parse_accepted_catalog({"schema": active.schema,
                                      "release_repository": active.release_repository, "corpora": rows})
    item = next(entry for entry in catalog.corpora if entry.source_id == source_id)
    if item.split_projection_sha256 is None or (predecessor and item.artifact_identity == predecessor.artifact_identity):
        raise ValueError("candidate must bind a new exact split artifact")
    tag = re.fullmatch(r"accepted-artifact/" + re.escape(source_id) + r"/([0-9a-f]{16,64})", item.release_tag)
    if tag is None or not item.artifact_identity.startswith(tag.group(1)):
        raise ValueError("candidate immutable release tag mismatch")
    if any(not _ASSET.fullmatch(asset) or asset in (".", "..") for asset in (item.package_asset, item.receipt_asset)):
        raise ValueError("invalid candidate asset basename")
    return IntakeCandidate(item, catalog, shard, base_digest)
