"""Rank explicit candidates by witnessed value paths in one bounded reverse graph."""
from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Sequence

from .accepted_catalog import AcceptedCatalog, accepted_catalog_sha256
from .errors import RepoSearchError


def _exact_id(value: object) -> bool:
    return isinstance(value, str) and value.startswith("lean:") and 5 < len(value) <= 512 and "\x00" not in value


def validate_ranking_request(target: str, candidates: Sequence[str], depth: int, max_edges: int) -> None:
    if (not _exact_id(target) or not 1 <= len(candidates) <= 32
            or not all(_exact_id(candidate) for candidate in candidates)
            or len(set(candidates)) != len(candidates)
            or not 0 <= depth <= 5 or not 1 <= max_edges <= 500):
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "rank-branches requires exact IDs, 1..32 distinct candidates, depth 0..5, edges 1..500")


def _validate_graph(catalog: AcceptedCatalog, source_id: str, target: str,
                    graph: dict[str, object], max_edges: int) -> None:
    item = next((c for c in catalog.corpora if c.source_id == source_id), None)
    if (item is None or graph.get("source_id") != source_id
            or graph.get("artifact_identity") != item.artifact_identity
            or graph.get("split_projection_sha256") != item.split_projection_sha256
            or graph.get("catalog_sha256") != accepted_catalog_sha256(catalog)
            or graph.get("query") != f"reverse_dependencies:{target}"):
        raise RepoSearchError("BLOCKED_GRAPH_BINDING", "ranking graph does not match accepted target identity")
    if graph.get("evidence_boundary") not in ("ELABORATED_DEPENDENCY", "COMPILED_REFERENCE", "STATIC_REFERENCE"):
        raise RepoSearchError("BLOCKED_GRAPH_BINDING", "unrecognized graph evidence boundary")
    complete = graph.get("complete_within_scope")
    found = graph.get("found")
    if type(complete) is not bool or type(found) is not bool:
        raise RepoSearchError("BLOCKED_GRAPH_BINDING", "invalid ranking graph status")
    expected = ("FOUND" if found else "UNKNOWN") if complete else "DEGRADED"
    if graph.get("status") != expected or (not found and graph.get("edges")):
        raise RepoSearchError("BLOCKED_GRAPH_BINDING", "inconsistent ranking graph status")
    _validate_edges(graph.get("edges"), max_edges)


def _validate_edges(edges: object, max_edges: int) -> None:
    if not isinstance(edges, list) or len(edges) > max_edges:
        raise RepoSearchError("BLOCKED_GRAPH_BINDING", "invalid ranking edge inventory")
    for edge in edges:
        if not isinstance(edge, dict) or not all(isinstance(edge.get(k), str) for k in (
                "source_id", "target_id", "relation", "evidence_grade", "producer")):
            raise RepoSearchError("BLOCKED_GRAPH_BINDING", "invalid ranking edge")
        if not _exact_id(edge["source_id"]) or not _exact_id(edge["target_id"]):
            raise RepoSearchError("BLOCKED_GRAPH_BINDING", "invalid ranking edge endpoint")


def _value_paths(edges: list[dict[str, object]], target: str, depth: int) -> dict[str, tuple[dict[str, object], ...]]:
    incoming: dict[str, list[dict[str, object]]] = defaultdict(list)
    for edge in edges:
        if edge["relation"] == "value_dependency" and edge["evidence_grade"] == "ELABORATED_VALUE_DEPENDENCY":
            incoming[str(edge["target_id"])].append(edge)
    paths: dict[str, tuple[dict[str, object], ...]] = {target: ()}
    queue = deque([target])
    while queue:
        node = queue.popleft()
        if len(paths[node]) >= depth:
            continue
        for edge in sorted(incoming[node], key=lambda row: (str(row["source_id"]), str(row["producer"]))):
            source = str(edge["source_id"])
            if source not in paths:
                paths[source] = (edge, *paths[node])
                queue.append(source)
    return paths


def rank_branches(catalog: AcceptedCatalog, source_id: str, target: str,
                  candidates: Sequence[str], graph: dict[str, object], *,
                  depth: int, max_edges: int) -> dict[str, object]:
    """Consume trusted query output, not arbitrary model-supplied graph claims."""
    validate_ranking_request(target, candidates, depth, max_edges)
    _validate_graph(catalog, source_id, target, graph, max_edges)
    exact = graph.get("evidence_boundary") == "ELABORATED_DEPENDENCY"
    complete = exact and graph["complete_within_scope"] is True
    edges = graph["edges"]
    if not isinstance(edges, list):
        raise TypeError("validated graph edges must be a list")
    paths = _value_paths(edges, target, depth) if exact and graph["found"] else {}
    ordered = sorted(set(candidates) & paths.keys(), key=lambda name: (len(paths[name]), name))
    ranked = [{"candidate_id": name, "distance": len(paths[name]), "path": list(paths[name])}
              for name in ordered]
    status = "DEGRADED"
    distance_kind = "UNAVAILABLE"
    if exact:
        distance_kind = "WITNESSED_UPPER_BOUND"
    if complete:
        status = "FOUND" if ranked else "UNKNOWN"
        distance_kind = "SHORTEST_WITHIN_BOUNDED_GRAPH"
    return {
        "schema": "theseus.repo-search.rank-branches.v1",
        "status": status,
        "target_id": target,
        "bounds": {"depth": depth, "max_edges": max_edges},
        "distance_kind": distance_kind,
        "ranked": ranked,
        "unwitnessed": sorted(set(candidates) - paths.keys()),
        "complete_within_scope": complete,
        **{key: graph[key] for key in (
            "source_id", "artifact_identity", "catalog_sha256", "source_revision",
            "source_kind", "source_authority", "created_from_authoritative_source",
            "created_from_authoritative_commit",
            "split_projection_sha256", "graph_backend", "scope_root_modules",
            "scope_root_modules_truncated", "scope_root_module_count", "scope_root_modules_sha256",
            "dependency_boundary", "evidence_boundary") if key in graph},
    }
