"""Offline corpus-awareness for the symbolic helper (#265)."""
from dataclasses import dataclass

from .accepted_catalog import AcceptedCatalog, accepted_catalog_sha256


@dataclass(frozen=True)
class CorpusReconciliation:
    source_id: str
    previous_catalog_sha256: str
    current_catalog_sha256: str
    reuse_allowed: bool
    federation_stale: bool
    reason: str
    availability: str = "NOT_CHECKED"


def selectable_sources(catalog: AcceptedCatalog) -> tuple[str, ...]:
    """Selection eligibility only, not observed backend availability."""
    return tuple(sorted(entry.source_id for entry in catalog.corpora))


def reconcile_corpus(previous: AcceptedCatalog, current: AcceptedCatalog,
                     source_id: str) -> CorpusReconciliation:
    """Compare trusted validated snapshots, not arbitrary evidence payloads."""
    before = next((entry for entry in previous.corpora if entry.source_id == source_id), None)
    after = next((entry for entry in current.corpora if entry.source_id == source_id), None)
    previous_digest = accepted_catalog_sha256(previous)
    current_digest = accepted_catalog_sha256(current)
    if before is None or after is None:
        reason = "ENTRY_NOT_IN_BOTH_SNAPSHOTS"
    elif previous.release_repository != current.release_repository:
        reason = "RELEASE_REPOSITORY_CHANGED"
    elif before != after:
        reason = "ACCEPTED_ENTRY_CHANGED"
    else:
        reason = "UNCHANGED_ACCEPTED_ENTRY"
    return CorpusReconciliation(source_id, previous_digest, current_digest,
                                reason == "UNCHANGED_ACCEPTED_ENTRY",
                                previous_digest != current_digest, reason)
