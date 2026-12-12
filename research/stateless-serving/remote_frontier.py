"""Bounded graph reads over a trusted, externally authorized SQL reader.

Provider-enforced read-only is preferred, not assumed for the isolated
rebuildable graph pilot. This adapter is not an authorization boundary and
accepts no caller-supplied SQL endpoint.
"""
import re
from hashlib import sha256

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.split_graph_query import _FRONTIER
from theseus_repo_search.turso_query import ReadCursor


def compact_graph_tables(item):
    pin = item.split_projection_sha256
    if not pin or not re.fullmatch(r"[0-9a-f]{64}", pin) or not re.fullmatch(r"[0-9a-f]{64}", item.artifact_identity):
        raise RepoSearchError("BLOCKED_PROJECTION_PROFILE", "valid graph identity and pin required")
    key = sha256(f"{item.source_id}:{item.artifact_identity}:{pin}".encode()).hexdigest()[:32]
    prefix = f"rs_split_{key}_"
    return prefix + "nodes", prefix + "edges", prefix + "meta"


class RemoteGraphConnection:
    """Reuse lexical metadata and the existing graph traversal contract."""

    def __init__(self, search, item, query_rows, *, graph_backend="remote"):
        self.search, self.query_rows = search, query_rows
        self.graph_backend = graph_backend
        self.nodes, self.edges, meta = compact_graph_tables(item)
        rows = query_rows(f"SELECT artifact_identity,split_projection_sha256 FROM public.{meta} LIMIT 2", ())
        if rows != [(item.artifact_identity, item.split_projection_sha256)]:
            raise RepoSearchError("BLOCKED_GRAPH_INTEGRITY", "remote graph identity mismatch")

    def prefetch_context_nodes(self, node_ids, provenance):
        prefetch = getattr(type(self.search), "prefetch_context_nodes", None)
        if callable(prefetch):
            prefetch(self.search, node_ids, provenance)

    def execute(self, sql, parameters=(), /):
        if not re.search(r"\bedges\b", sql, flags=re.IGNORECASE):
            return self.search.execute(sql, parameters)
        if not _FRONTIER.fullmatch(sql) or sql.count("?") != len(parameters):
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "unsupported remote graph statement")
        limit = parameters[-1]
        if (type(limit) is not int or not 1 <= limit <= 501
                or len(parameters) > 502
                or any(not isinstance(node, str) for node in parameters[:-1])):
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "invalid remote frontier")
        endpoint = "a" if "WHERE source_id IN" in sql else "b"
        placeholders = ",".join("%s" for _ in parameters[:-1])
        rows = self.query_rows(
            f"SELECT a.id AS source_id,b.id AS target_id,e.relation,e.evidence_grade,e.producer "
            f"FROM public.{self.edges} e JOIN public.{self.nodes} a ON e.source_key=a.node_key "
            f"JOIN public.{self.nodes} b ON e.target_key=b.node_key "
            f"WHERE {endpoint}.id IN ({placeholders}) "
            "ORDER BY relation,target_id,source_id,producer LIMIT %s",
            parameters,
        )
        if len(rows) > limit or any(len(row) != 5 or any(not isinstance(v, str) for v in row) for row in rows):
            raise RepoSearchError("BLOCKED_GRAPH_INTEGRITY", "invalid remote graph rows")
        return ReadCursor(rows)
