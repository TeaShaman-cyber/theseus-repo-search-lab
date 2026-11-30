"""Reversible bounded evidence packets, not semantic compression."""
from __future__ import annotations

import json

from .errors import RepoSearchError
from .json_contract import require_fields

_SCHEMA = "theseus.repo-search.evidence-packet.v1"
_REQUIRED_IDENTITY = ("source_id", "artifact_identity", "catalog_sha256", "source_revision", "target_id")
_OPTIONAL_IDENTITY = (
    "split_projection_sha256", "scope_root_modules", "scope_root_modules_truncated",
    "scope_root_module_count", "scope_root_modules_sha256", "dependency_boundary",
    "evidence_boundary", "source_kind", "created_from_authoritative_commit",
    "created_from_authoritative_source", "source_authority", "graph_backend",
)


def packet_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def validate_packet_bounds(source_token_budget: int, max_bytes: int) -> None:
    if (type(source_token_budget) is not int or not 1 <= source_token_budget <= 4000
            or type(max_bytes) is not int or not 1 <= max_bytes <= 262144):
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "source token budget 1..4000; packet byte budget 1..262144")


def _shared_identity(ranking: dict[str, object], context: dict[str, object]) -> dict[str, object]:
    for key in _REQUIRED_IDENTITY:
        if not isinstance(ranking.get(key), str) or not ranking[key] or ranking[key] != context.get(key):
            raise RepoSearchError("BLOCKED_QUERY_IDENTITY", f"packet identity differs: {key}")
    shared = {key: ranking[key] for key in _REQUIRED_IDENTITY}
    for key in _OPTIONAL_IDENTITY:
        if key in ranking and key in context:
            if packet_bytes(ranking[key]) != packet_bytes(context[key]):
                raise RepoSearchError("BLOCKED_QUERY_IDENTITY", f"packet identity differs: {key}")
            shared[key] = ranking[key]
        elif key == "split_projection_sha256" and (key in ranking or key in context):
            raise RepoSearchError("BLOCKED_QUERY_IDENTITY", "packet split identity missing")
    return shared


def _intern_paths(rows: object) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    if not isinstance(rows, list):
        raise RepoSearchError("BLOCKED_PACKET", "ranked rows must be an array")
    edges: list[dict[str, object]] = []
    ids: dict[bytes, int] = {}
    ranked = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("path"), list):
            raise RepoSearchError("BLOCKED_PACKET", "invalid ranked path")
        path = []
        for edge in row["path"]:
            if not isinstance(edge, dict):
                raise RepoSearchError("BLOCKED_PACKET", "invalid edge object")
            key = packet_bytes(edge)
            if key not in ids:
                ids[key] = len(edges)
                edges.append(edge)
            path.append(ids[key])
        ranked.append({**row, "path": path})
    return ranked, edges


def assemble_packet(ranking: dict[str, object], context: dict[str, object], *,
                    source_token_budget: int, max_bytes: int) -> dict[str, object]:
    validate_packet_bounds(source_token_budget, max_bytes)
    shared = _shared_identity(ranking, context)
    estimate = context.get("estimated_tokens")
    if type(estimate) is not int or not 0 <= estimate <= source_token_budget:
        raise RepoSearchError("BLOCKED_PACKET", "invalid source token estimate")
    if ranking.get("status") not in ("FOUND", "UNKNOWN", "DEGRADED") or context.get("status") not in ("FOUND", "DEGRADED"):
        raise RepoSearchError("BLOCKED_PACKET", "invalid evidence status")
    ranked, edges = _intern_paths(ranking.get("ranked"))
    status = "DEGRADED" if "DEGRADED" in (ranking["status"], context["status"]) else ranking["status"]
    packet = {
        "schema": _SCHEMA, "status": status, "max_bytes": max_bytes,
        "source_token_budget": source_token_budget, "shared": shared,
        "ranking": {**{k: v for k, v in ranking.items() if k not in shared}, "ranked": ranked},
        "context": {k: v for k, v in context.items() if k not in shared},
        "edges": edges,
    }
    size = len(packet_bytes(packet))
    if size > max_bytes:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", f"packet byte budget exceeded: {size} > {max_bytes}")
    return packet


def _restore_paths(rows: object, edges: object) -> list[dict[str, object]]:
    if not isinstance(rows, list) or not isinstance(edges, list):
        raise RepoSearchError("BLOCKED_PACKET", "invalid packet arrays")
    result = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("path"), list):
            raise RepoSearchError("BLOCKED_PACKET", "invalid path references")
        path = []
        for index in row["path"]:
            if type(index) is not int or not 0 <= index < len(edges):
                raise RepoSearchError("BLOCKED_PACKET", "invalid edge reference")
            path.append(edges[index])
        result.append({**row, "path": path})
    return result


def expand_packet(packet: dict[str, object]) -> tuple[dict[str, object], dict[str, object]]:
    """Decode only canonical packets; does not authenticate their origin."""
    try:
        require_fields(packet, "packet", {"schema", "status", "max_bytes", "source_token_budget",
                                         "shared", "ranking", "context", "edges"})
        shared, ranking, context = (packet[key] for key in ("shared", "ranking", "context"))
        if not isinstance(shared, dict) or not isinstance(ranking, dict) or not isinstance(context, dict):
            raise TypeError("invalid packet objects")
        if shared.keys() & (ranking.keys() | context.keys()):
            raise ValueError("shared fields overlap residuals")
        rank = {**shared, **ranking, "ranked": _restore_paths(ranking.get("ranked"), packet["edges"])}
        source = {**shared, **context}
        max_bytes, token_budget = packet["max_bytes"], packet["source_token_budget"]
        if not isinstance(max_bytes, int) or not isinstance(token_budget, int):
            raise TypeError("invalid packet bounds")
        restored = assemble_packet(rank, source, max_bytes=max_bytes, source_token_budget=token_budget)
        if packet_bytes(restored) != packet_bytes(packet):
            raise ValueError("noncanonical packet")
        return rank, source
    except (ValueError, TypeError, KeyError) as exc:
        raise RepoSearchError("BLOCKED_PACKET", "invalid evidence packet") from exc
