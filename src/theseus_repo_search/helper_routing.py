"""Pure follow-up decisions; no execution or external decision-schema authority."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .accepted_catalog import AcceptedCatalog, accepted_catalog_sha256
from .helper_corpus import CorpusReconciliation, reconcile_corpus
from .multicorpus import MultiCorpusResult

DecisionStatus = Literal["READY", "PROBE", "UNKNOWN", "NO_CALL", "ERROR"]


@dataclass(frozen=True)
class FollowupDecision:
    status: DecisionStatus
    reason: str
    candidate_id: str
    reconciliation: CorpusReconciliation | None = None
    artifact_identity: str | None = None
    argv: tuple[str, ...] | None = None
    text: str | None = None
    availability: str = "NOT_CHECKED"
    source_id: str | None = None


def _exact_id(value: str) -> bool:
    return value.startswith("lean:") and 5 < len(value) <= 512 and "\x00" not in value


def recommend_followup(result: MultiCorpusResult, previous: AcceptedCatalog,
                       current: AcceptedCatalog, candidate_id: str, intent: str,
                       *, target: str | None = None) -> FollowupDecision:
    """Recommend from trusted retrieval and validated catalog objects, not model JSON."""
    if intent not in ("snippet", "deps", "path"):
        return FollowupDecision("NO_CALL", "OUT_OF_SCOPE", candidate_id)
    if result.catalog_sha256 != accepted_catalog_sha256(previous):
        return FollowupDecision("ERROR", "CATALOG_BINDING_MISMATCH", candidate_id)
    occurrences = result.hits if result.groups is None else (
        member for group in result.groups for member in group
    )
    matches = [member for member in occurrences if member.candidate_id == candidate_id]
    if len(matches) != 1:
        return FollowupDecision("ERROR", "SELECTION_NOT_UNIQUE", candidate_id)
    member = matches[0]
    entry = next((item for item in previous.corpora if item.source_id == member.source_id), None)
    if entry is None:
        return FollowupDecision("ERROR", "SOURCE_NOT_IN_PREVIOUS_CATALOG", candidate_id, source_id=member.source_id)
    identity = member.hit.declaration_id or member.hit.source_row_id
    if not identity or candidate_id != f"{member.source_id}::{identity}":
        return FollowupDecision("ERROR", "CANDIDATE_BINDING_MISMATCH", candidate_id, source_id=member.source_id)
    reconciliation = reconcile_corpus(previous, current, member.source_id)

    def decide(status: DecisionStatus, reason: str, *, argv: tuple[str, ...] | None = None,
               text: str | None = None) -> FollowupDecision:
        return FollowupDecision(status, reason, candidate_id, reconciliation,
                                entry.artifact_identity, argv, text, source_id=member.source_id)

    if not reconciliation.reuse_allowed:
        return decide("UNKNOWN", reconciliation.reason)
    if intent == "snippet":
        if not member.hit.text:
            return decide("UNKNOWN", "NO_SOURCE_TEXT")
        return decide("READY", "REUSE_EXISTING_TEXT", text=member.hit.text)
    if member.source_id.startswith("-") or "\x00" in member.source_id:
        return decide("ERROR", "INVALID_CLI_SOURCE_ID")
    root = member.hit.declaration_id
    if root is None:
        return decide("UNKNOWN", "NO_EXACT_GRAPH_BINDING")
    if not _exact_id(root):
        return decide("ERROR", "INVALID_GRAPH_BINDING")
    if intent == "deps":
        return decide("PROBE", "EXACT_DEPENDENCY_PROBE",
                      argv=("query", "deps", member.source_id, root,
                            "--depth", "1", "--max-edges", "200"))
    if target is None:
        return decide("UNKNOWN", "NO_EXACT_TARGET")
    if not _exact_id(target):
        return decide("ERROR", "INVALID_TARGET")
    return decide("PROBE", "EXACT_PATH_CONTEXT_PROBE",
                  argv=("query", "path-context", member.source_id, root, target,
                        "--depth", "5", "--max-edges", "200", "--token-budget", "1000"))
