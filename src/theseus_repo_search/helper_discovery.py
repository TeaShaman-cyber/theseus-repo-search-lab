"""Compose bounded native discovery without inventing evidence or retrying."""
from __future__ import annotations

from collections.abc import Callable
from typing import cast

from .accepted_catalog import AcceptedCatalog, accepted_catalog_sha256
from .errors import RepoSearchError

CONTEXT_DEPTH = 1
CONTEXT_MAX_EDGES = 30
CONTEXT_TOKEN_BUDGET = 1000


def validate_discovery_limit(limit: int) -> None:
    if type(limit) is not int or not 1 <= limit <= 2:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "discover context-limit must be 1..2")


def _exact_pair(hit: dict[str, object], identities: dict[str, str]) -> tuple[str, str] | None:
    source, root = hit.get("source_id"), hit.get("declaration_id")
    revision = hit.get("source_revision", hit.get("source_commit"))
    if not isinstance(source, str) or source not in identities:
        return None
    if not isinstance(root, str) or not root.startswith("lean:") or not 5 < len(root) <= 512 or "\x00" in root:
        return None
    if (hit.get("candidate_id") != f"{source}::{root}" or
            hit.get("artifact_identity") != identities[source] or not isinstance(revision, str) or not revision):
        return None
    return source, root


def _context_row(hit: dict[str, object], pair: tuple[str, str], digest: str,
                 read_context: Callable[[str, str], dict[str, object]]) -> dict[str, object]:
    source, root = pair
    row: dict[str, object] = {"source_id": source, "root": root, "candidate_id": hit["candidate_id"]}
    evidence = read_context(source, root)
    status = evidence.get("status")
    if status in ("UNAVAILABLE", "BLOCKED", "ERROR") or (status == "DEGRADED" and "code" in evidence):
        return {**row, "status": status, "failure": evidence}
    expected = (source, root, digest, hit["artifact_identity"],
                hit.get("source_revision", hit.get("source_commit")))
    observed = tuple(evidence.get(key) for key in
                     ("source_id", "target_id", "catalog_sha256", "artifact_identity", "source_revision"))
    if observed != expected:
        return {**row, "status": "BLOCKED_IDENTITY"}
    if status not in ("FOUND", "DEGRADED", "UNKNOWN"):
        return {**row, "status": "ERROR", "code": "INVALID_CONTEXT_STATUS"}
    return {**row, "status": status, "evidence": evidence}


def compose_discovery(catalog: AcceptedCatalog, discovery: dict[str, object],
                      read_context: Callable[[str, str], dict[str, object]], *,
                      context_limit: int = 2) -> dict[str, object]:
    """Accept only internally retrieved evidence from one validated catalog snapshot."""
    validate_discovery_limit(context_limit)
    digest = accepted_catalog_sha256(catalog)
    contexts: list[dict[str, object]] = []
    result: dict[str, object] = {
        "schema": "theseus.repo-search.discovery.v1", "status": discovery["status"],
        "discovery": discovery, "contexts": contexts, "omitted_exact": [],
        "unbound_hits": 0,
        "bounds": {"context_limit": context_limit, "context_token_budget": CONTEXT_TOKEN_BUDGET,
                   "context_depth": CONTEXT_DEPTH, "context_max_edges": CONTEXT_MAX_EDGES},
        "boundary": "Bounded retrieval and source context, not proof, semantic rank or global absence.",
    }
    if discovery.get("catalog_sha256") != digest:
        return {**result, "status": "BLOCKED", "code": "BLOCKED_QUERY_IDENTITY"}
    hits = cast(list[dict[str, object]], discovery["hits"])
    if not hits:
        return result
    identities = {item.source_id: item.artifact_identity for item in catalog.corpora}
    exact: dict[tuple[str, str], dict[str, object]] = {}
    unbound = 0
    for hit in hits:
        pair = _exact_pair(hit, identities)
        if pair is None:
            unbound += 1
        else:
            exact.setdefault(pair, hit)
    selected = list(exact)[:context_limit]
    omitted = [{"source_id": source, "root": root} for source, root in list(exact)[context_limit:]]
    result["unbound_hits"], result["omitted_exact"] = unbound, omitted
    if unbound or omitted or not selected or discovery.get("graph_status") != "FOUND":
        result["status"] = "DEGRADED"
    for pair in selected:
        row = _context_row(exact[pair], pair, digest, read_context)
        contexts.append(row)
        if row["status"] != "FOUND":
            result["status"] = "DEGRADED"
    return result
