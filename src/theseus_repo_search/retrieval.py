from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from math import ceil
from pathlib import Path
from typing import Any, Literal

from .errors import RepoSearchError, transport_phase
from .fts_retry import FtsRetry
from .generated_source_links import SourceLinks, resolve_link_row
from .graph import GraphResult, dependencies
from .model import EvidenceGrade
from .projection import (
    ProjectionProvenance,
    QueryConnection,
    read_projection_provenance,
)
from .sources import lean_module_source_path

ROOT_CONTEXT_MAX_TOKENS = 8192

SearchMode = Literal["discovery", "evidence"]
SearchMatchMode = Literal["exact", "single_term", "any_terms", "all_terms"]


@dataclass(frozen=True)
class SearchHit:
    declaration_id: str | None
    declaration_hint: str | None
    source_kind: str
    source_revision: str
    source_authority: dict[str, object] | None
    source_path: str | None
    source_start_line: int | None
    source_end_line: int | None
    evidence_grade: EvidenceGrade
    score: float
    text: str | None
    created_from_authoritative_source: bool
    query_mode: SearchMode = "discovery"
    match_mode: SearchMatchMode = "exact"
    source_row_id: str | None = None

    @property
    def source_commit(self) -> str:
        if self.source_kind != "git":
            raise AttributeError("archive search provenance has no source_commit field")
        return self.source_revision

    @property
    def created_from_authoritative_commit(self) -> bool:
        if self.source_kind != "git":
            raise AttributeError(
                "archive search provenance has no created_from_authoritative_commit field"
            )
        return self.created_from_authoritative_source


def _node_lookup_statement(revision_column: str) -> str:
    return ("SELECT id, name, source_path, source_start_line, source_end_line, "
            f"{revision_column}, module FROM nodes WHERE id = ?")


def _node_row_by_id(
    conn: QueryConnection, node_id: str, *, revision_column: str
):
    return conn.execute(_node_lookup_statement(revision_column), (node_id,)).fetchone()


def _unique_node_id(conn: QueryConnection, query: str) -> str | None:
    if query.startswith("lean:"):
        row = conn.execute("SELECT id FROM nodes WHERE id = ?", (query,)).fetchone()
        return None if row is None else str(row[0])

    row = conn.execute("SELECT id FROM nodes WHERE id = ?", (f"lean:{query}",)).fetchone()
    if row is not None:
        return str(row[0])

    suffix_rows = conn.execute(
        "SELECT id FROM nodes WHERE id LIKE ? ORDER BY id",
        (f"%.{query}",),
    ).fetchall()
    suffix_ids = sorted({str(row[0]) for row in suffix_rows})
    if len(suffix_ids) == 1:
        return suffix_ids[0]

    name_rows = conn.execute(
        "SELECT id FROM nodes WHERE name = ? ORDER BY id",
        (query,),
    ).fetchall()
    name_ids = sorted({str(row[0]) for row in name_rows})
    if len(name_ids) == 1:
        return name_ids[0]
    return None


def _required_node_id(conn: QueryConnection, query: str) -> str:
    node_id = _unique_node_id(conn, query)
    if node_id is not None:
        return node_id

    if query.startswith("lean:"):
        candidates: list[str] = []
    else:
        suffix_rows = conn.execute(
            "SELECT id FROM nodes WHERE id LIKE ? OR name = ? ORDER BY id",
            (f"%.{query}", query),
        ).fetchall()
        candidates = sorted({str(row[0]) for row in suffix_rows})
    if candidates:
        raise RepoSearchError(
            "UNKNOWN",
            f"ambiguous declaration {query}: {', '.join(candidates)}",
        )
    raise RepoSearchError("UNKNOWN", f"declaration not found: {query}")


_EXACT_SOURCE_PREDICATE = (
    "source_path = ? AND source_start_line = ? AND source_end_line = ? AND declaration_hint IN (?, ?)"
)


def _unique_source_statement(revision_column: str, predicate: str) -> str:
    return (
        f"SELECT id, {revision_column}, source_path, source_start_line, source_end_line, "
        "declaration_hint, text FROM sources WHERE id = "
        "(SELECT CASE WHEN count(*) = 1 THEN min(id) END FROM "
        f"(SELECT id FROM sources WHERE {predicate} LIMIT 2))"
    )


def _unique_source_row(conn: QueryConnection, revision_column: str, predicate: str,
                       parameters: tuple[object, ...]):
    # Resolve uniqueness using only IDs; transfer text only for the selected row.
    return conn.execute(_unique_source_statement(revision_column, predicate), parameters).fetchone()


def _source_row_for_node(
    conn: QueryConnection, node_row, *, revision_column: str, require_bound_location: bool = False,
    allow_qualified_hint: bool = False,
):
    _, name, source_path, source_start_line, source_end_line, _, module = node_row
    if require_bound_location:
        if source_path is None or source_start_line is None or source_end_line is None:
            return None
        return _unique_source_row(
            conn, revision_column,
            _EXACT_SOURCE_PREDICATE,
            (source_path, source_start_line, source_end_line, name,
             str(node_row[0]).removeprefix("lean:") if allow_qualified_hint else name),
        )
    if source_path is not None:
        if source_start_line is not None:
            containing = _unique_source_row(
                conn, revision_column,
                "source_path = ? AND source_start_line <= ? AND source_end_line >= ?",
                (source_path, source_start_line, source_start_line),
            )
            if containing is not None:
                return containing
        singleton = _unique_source_row(conn, revision_column, "source_path = ?", (source_path,))
        if singleton is not None:
            return singleton

    fallback_path = (
        source_path if source_path is not None else lean_module_source_path(str(module))
    )
    return _unique_source_row(
        conn, revision_column, "source_path = ? AND declaration_hint = ?",
        (fallback_path, name),
    )


def _exact_hit(
    conn: QueryConnection, query: str, *, provenance: ProjectionProvenance
) -> SearchHit | None:
    node_id = _unique_node_id(conn, query)
    if node_id is None:
        return None
    node_row = _node_row_by_id(
        conn, node_id, revision_column=provenance.revision_column
    )
    assert node_row is not None
    source_row = _source_row_for_node(
        conn, node_row, revision_column=provenance.revision_column,
        require_bound_location=provenance.requires_exact_source_binding,
        allow_qualified_hint=provenance.source_binding_policy is not None,
    )
    if source_row is None:
        return SearchHit(
            declaration_id=node_id,
            declaration_hint=str(node_row[1]),
            source_kind=provenance.source_kind,
            source_revision=str(node_row[5]),
            source_authority=provenance.source_authority,
            source_path=None if node_row[2] is None else str(node_row[2]),
            source_start_line=node_row[3],
            source_end_line=node_row[4],
            evidence_grade=EvidenceGrade.LEXICAL_HIT,
            score=0.0,
            text=None,
            created_from_authoritative_source=provenance.created_from_authoritative_source,
        )
    return SearchHit(
        declaration_id=node_id,
        declaration_hint=None if source_row[5] is None else str(source_row[5]),
        source_kind=provenance.source_kind,
        source_revision=str(source_row[1]),
        source_authority=provenance.source_authority,
        source_path=str(source_row[2]),
        source_start_line=int(source_row[3]),
        source_end_line=int(source_row[4]),
        evidence_grade=EvidenceGrade.LEXICAL_HIT,
        score=0.0,
        text=str(source_row[6]),
        created_from_authoritative_source=provenance.created_from_authoritative_source,
        source_row_id=str(source_row[0]),
    )


# Bound SQL variables even for local callers with limits above hosted limits.
_BINDING_BATCH_SIZE = 50


def _binding_rows(conn: QueryConnection, hints: list[str], *,
                  allow_qualified_hint: bool) -> dict[str, list[tuple]]:
    """Read each distinct hint once, retaining every ambiguous node."""
    grouped: dict[str, list[tuple]] = {hint: [] for hint in hints}
    names = list(grouped)
    for start in range(0, len(names), _BINDING_BATCH_SIZE):
        batch = names[start:start + _BINDING_BATCH_SIZE]
        members = set(batch)
        placeholders = ",".join("?" for _ in batch)
        sql = f"SELECT id, name, source_path, source_start_line, source_end_line FROM nodes WHERE name IN ({placeholders})"
        args = tuple(batch)
        if allow_qualified_hint:
            sql += f" OR id IN ({placeholders})"
            args += tuple(f"lean:{hint}" for hint in batch)
        for node_id, name, path, lo, hi in conn.execute(sql + " ORDER BY id", args):
            keys = {name}
            if allow_qualified_hint and node_id.startswith("lean:"):
                keys.add(node_id.removeprefix("lean:"))
            for key in keys & members:
                grouped[key].append((node_id, path, lo, hi))
    return grouped


def _declaration_id_for_hit(
    rows: list[tuple],
    *,
    source_path: str,
    source_start_line: int,
    source_end_line: int,
    require_exact_binding: bool = False,
) -> str | None:
    if not rows:
        return None

    exact = [
        str(row[0])
        for row in rows
        if row[1] == source_path
        and row[2] == source_start_line
        and row[3] == source_end_line
    ]
    if len(exact) == 1:
        return exact[0]

    if require_exact_binding:
        return None

    containing = [
        str(row[0])
        for row in rows
        if row[1] == source_path
        and row[2] is not None
        and source_start_line <= int(row[2]) <= source_end_line
    ]
    if len(containing) == 1:
        return containing[0]

    path_ids = sorted({str(row[0]) for row in rows if row[1] == source_path})
    if len(path_ids) == 1:
        return path_ids[0]

    ids = sorted({str(row[0]) for row in rows})
    return ids[0] if len(ids) == 1 else None


def _lexical_declaration_ids(conn: QueryConnection, rows, provenance: ProjectionProvenance) -> list[str | None]:
    """Keep the original bindings; recover legacy qualified hints only by exact coordinates."""
    bindings = _binding_rows(conn, [str(row[5]) for row in rows if row[5] is not None],
                             allow_qualified_hint=provenance.source_binding_policy is not None)
    def resolve(row, candidates, *, exact):
        return _declaration_id_for_hit(candidates, source_path=str(row[2]),
                                       source_start_line=int(row[3]), source_end_line=int(row[4]),
                                       require_exact_binding=exact)
    ids = [resolve(row, bindings.get(row[5], []), exact=provenance.requires_exact_source_binding)
           for row in rows]
    if not provenance.is_legacy_git or provenance.source_binding_policy is not None:
        return ids
    # A short-name candidate (including an ambiguous one) retains its old
    # semantics. Never run the legacy path/name fallback on newly found IDs.
    pending = [index for index, row in enumerate(rows)
               if ids[index] is None and isinstance(row[5], str) and "." in row[5]
               and not bindings.get(row[5])]
    keys = list(dict.fromkeys("lean:" + rows[index][5] for index in pending))
    qualified: dict[str, list[tuple]] = {key: [] for key in keys}
    for start in range(0, len(keys), _BINDING_BATCH_SIZE):
        batch = keys[start:start + _BINDING_BATCH_SIZE]
        placeholders = ",".join("?" for _ in batch)
        for candidate in conn.execute(
            "SELECT id, source_path, source_start_line, source_end_line "
            f"FROM nodes WHERE id IN ({placeholders}) ORDER BY id", tuple(batch)
        ):
            qualified[candidate[0]].append(candidate)
    for index in pending:
        row = rows[index]
        ids[index] = resolve(row, qualified["lean:" + row[5]], exact=True)
    return ids


def search(
    db_path: Path,
    query: str,
    *,
    limit: int = 10,
    mode: SearchMode = "discovery",
) -> list[SearchHit]:
    with sqlite3.connect(db_path) as conn:
        return search_connection(conn, query, limit=limit, mode=mode)


def search_connection(
    conn: QueryConnection, query: str, *, limit: int = 10, mode: SearchMode = "discovery",
    fts_retry: FtsRetry | None = None,
    provenance: ProjectionProvenance | None = None,
    lexical_reader: Callable[[list[str], str, int], list[tuple[Any, ...]]] | None = None,
) -> list[SearchHit]:
    if mode not in {"discovery", "evidence"}:
        raise ValueError(f"unsupported search mode: {mode}")
    if limit <= 0:
        return []
    if provenance is None:
        with transport_phase("PROVENANCE"):
            provenance = read_projection_provenance(conn)
    with transport_phase("EXACT_LOOKUP"):
        exact = _exact_hit(conn, query, provenance=provenance)
    if exact is not None:
        return [replace(exact, query_mode=mode, match_mode="exact")]

    terms = re.findall(r"\w+", query, flags=re.UNICODE)
    if not terms:
        return []
    if len(terms) == 1:
        operator = " OR "
        match_mode: SearchMatchMode = "single_term"
    elif mode == "evidence":
        operator = " AND "
        match_mode = "all_terms"
    else:
        operator = " OR "
        match_mode = "any_terms"
    fts_query = operator.join(f'"{term}"' for term in terms)
    def read_fts():
        if lexical_reader is not None:
            return lexical_reader(terms, operator.strip(), limit)
        # FTS5's hidden rank column enables LIMIT-aware top-K retrieval without a full sort.
        ranked_rows = conn.execute(
            f"SELECT s.id, s.{provenance.revision_column}, s.source_path, s.source_start_line, "
            "s.source_end_line, s.declaration_hint, s.text, sources_fts.rank AS rank "
            "FROM sources_fts JOIN sources s ON s.rowid = sources_fts.rowid "
            "WHERE sources_fts MATCH ? "
            "ORDER BY sources_fts.rank LIMIT ?",
            (fts_query, limit + 1),
        ).fetchall()
        if (
            len(ranked_rows) > limit
            and ranked_rows[limit - 1][7] == ranked_rows[limit][7]
        ):
            # A tie crossing the K/K+1 boundary needs the original deterministic membership.
            return conn.execute(
                f"SELECT s.id, s.{provenance.revision_column}, s.source_path, s.source_start_line, "
                "s.source_end_line, s.declaration_hint, s.text, bm25(sources_fts) AS rank "
                "FROM sources_fts JOIN sources s ON s.rowid = sources_fts.rowid "
                "WHERE sources_fts MATCH ? "
                "ORDER BY rank, s.source_path, s.source_start_line LIMIT ?",
                (fts_query, limit),
            ).fetchall()
        return sorted(
            ranked_rows[:limit],
            key=lambda row: (float(row[7]), str(row[2]), int(row[3])),
        )
    with transport_phase("FTS_MATCH_RANK"):
        rows = read_fts() if fts_retry is None else fts_retry.execute(read_fts)
    with transport_phase("BIND_HITS"):
        declaration_ids = _lexical_declaration_ids(conn, rows, provenance)
    return [
        SearchHit(
            declaration_id=declaration_id,
            declaration_hint=None if row[5] is None else str(row[5]),
            source_kind=provenance.source_kind,
            source_revision=str(row[1]),
            source_authority=provenance.source_authority,
            source_path=str(row[2]),
            source_start_line=int(row[3]),
            source_end_line=int(row[4]),
            evidence_grade=EvidenceGrade.LEXICAL_HIT,
            score=float(row[7]),
            text=str(row[6]),
            created_from_authoritative_source=provenance.created_from_authoritative_source,
            query_mode=mode,
            match_mode=match_mode,
            source_row_id=str(row[0]),
        )
        for row, declaration_id in zip(rows, declaration_ids, strict=True)
    ]


def _context_chunk(
    conn: QueryConnection,
    node_id: str,
    distance: int,
    *,
    provenance: ProjectionProvenance,
    source_links: SourceLinks | None = None,
):
    node_row = _node_row_by_id(
        conn, node_id, revision_column=provenance.revision_column
    )
    if node_row is None:
        return None
    source_row = _source_row_for_node(
        conn, node_row, revision_column=provenance.revision_column,
        require_bound_location=provenance.requires_exact_source_binding,
        allow_qualified_hint=provenance.source_binding_policy is not None,
    )
    link_metadata = {}
    if source_row is None and source_links is not None:
        link = source_links.find(node_id)
        if link is not None:
            source_row = resolve_link_row(conn, node_row, link, provenance.source_revision)
            if link.parent_id is not None:
                parent = _node_row_by_id(conn, link.parent_id, revision_column=provenance.revision_column)
                if parent is None or parent[5] != provenance.source_revision or parent[6] != link.module:
                    raise RepoSearchError("BLOCKED_SOURCE_LINK_INTEGRITY", "equation parent mismatch")
                parent_source = _source_row_for_node(
                    conn, parent, revision_column=provenance.revision_column,
                    require_bound_location=provenance.requires_exact_source_binding,
                    allow_qualified_hint=provenance.source_binding_policy is not None,
                )
                if parent_source is None or parent_source != source_row:
                    raise RepoSearchError("BLOCKED_SOURCE_LINK_INTEGRITY", "equation parent chunk mismatch")
            link_metadata = {"source_link": source_links.metadata(link)}
    if source_row is None:
        return None
    return {
        **link_metadata,
        "declaration_id": node_id,
        "declaration_hint": None if source_row[5] is None else str(source_row[5]),
        "source_kind": provenance.source_kind,
        "source_revision": str(source_row[1]),
        "source_authority": provenance.source_authority,
        "source_path": str(source_row[2]),
        "source_start_line": int(source_row[3]),
        "source_end_line": int(source_row[4]),
        "evidence_grade": EvidenceGrade.LEXICAL_HIT.value,
        "distance": distance,
        "text": str(source_row[6]),
    }


def context(
    db_path: Path,
    name: str,
    *,
    depth: int = 1,
    token_budget: int = 4000,
    source_links: SourceLinks | None = None,
    source_links_loader: Callable[[frozenset[str]], SourceLinks | None] | None = None,
) -> dict[str, object]:
    graph_result = dependencies(db_path, name, depth=depth)
    with sqlite3.connect(db_path) as conn:
        return context_connection(
            conn, name, graph_result=graph_result, token_budget=token_budget,
            source_links=source_links, source_links_loader=source_links_loader,
        )


def context_connection(
    conn: QueryConnection,
    name: str,
    *,
    graph_result: GraphResult,
    token_budget: int = 4000,
    source_links: SourceLinks | None = None,
    source_links_loader: Callable[[frozenset[str]], SourceLinks | None] | None = None,
) -> dict[str, object]:
    provenance = read_projection_provenance(conn)
    if source_links is not None:
        source_links.verify_projection(conn, provenance.source_kind, provenance.source_revision)
        source_links_loader = None
    target_id = _required_node_id(conn, name)
    distances: dict[str, int] = {target_id: 0}
    for edge in graph_result.edges:
        target = str(edge["target_id"])
        edge_depth_raw = edge["depth"]
        if isinstance(edge_depth_raw, bool) or not isinstance(edge_depth_raw, int):
            raise RepoSearchError(
                "BLOCKED_PROJECTION_INTEGRITY",
                "graph edge depth must be an integer",
            )
        edge_depth = edge_depth_raw
        distances[target] = min(distances.get(target, edge_depth), edge_depth)

    # Only adapters explicitly implementing this bounded optimization participate.
    prefetch = getattr(type(conn), "prefetch_context_nodes", None)
    if callable(prefetch):
        prefetch(conn, tuple(distances), provenance)

    candidates = []
    missing_source = []
    for node_id, distance in sorted(distances.items(), key=lambda item: (item[1], item[0])):
        chunk = _context_chunk(
            conn, node_id, distance, provenance=provenance, source_links=source_links
        )
        if chunk is not None:
            candidates.append(chunk)
        else:
            missing_source.append({"declaration_id": node_id, "distance": distance})

    if source_links is None and source_links_loader is not None and missing_source:
        missing_node_ids = frozenset(
            str(item["declaration_id"]) for item in missing_source
        )
        loaded_source_links = source_links_loader(missing_node_ids)
        if loaded_source_links is not None:
            loaded_source_links.verify_projection(
                conn, provenance.source_kind, provenance.source_revision
            )
            unresolved = []
            for item in missing_source:
                node_id = str(item["declaration_id"])
                distance = distances[node_id]
                chunk = _context_chunk(
                    conn, node_id, distance,
                    provenance=provenance, source_links=loaded_source_links,
                )
                if chunk is not None:
                    candidates.append(chunk)
                else:
                    unresolved.append(item)
            missing_source = unresolved

    candidates.sort(
        key=lambda item: (
            int(item["distance"]),
            str(item["source_path"]),
            int(item["source_start_line"]),
            str(item["declaration_id"]),
        )
    )

    selected: list[dict[str, object]] = []
    omitted: list[dict[str, object]] = []
    total_chars = 0
    for chunk in candidates:
        text = str(chunk["text"])
        candidate_chars = total_chars + len(text)
        if omitted or ceil(candidate_chars / 4) > token_budget:
            omitted.append({
                **{k: v for k, v in chunk.items() if k != "text"},
                "estimated_tokens": ceil(len(text) / 4),
                "reason": "TOKEN_BUDGET",
            })
            continue
        selected.append(chunk)
        total_chars = candidate_chars

    if graph_result.source_kind == "git":
        for chunk in selected + omitted:
            chunk["source_commit"] = chunk.pop("source_revision")
            chunk.pop("source_kind", None)
            chunk.pop("source_authority", None)
    result: dict[str, object] = {
        "query": name,
        "target_id": target_id,
        "chunks": selected,
        "status": "DEGRADED" if omitted or missing_source or not graph_result.complete_within_scope else "FOUND",
        "omitted_chunks": omitted,
        "missing_source": missing_source,
        "graph_edges": list(graph_result.edges),
        "estimated_tokens": ceil(total_chars / 4) if total_chars else 0,
        "token_estimate_method": "ceil(chars/4)",
        "scope_root_modules": list(graph_result.scope_root_modules),
        "dependency_boundary": graph_result.dependency_boundary,
        "complete_within_scope": graph_result.complete_within_scope,
        "evidence_boundary": graph_result.evidence_boundary,
    }
    if graph_result.source_kind == "git":
        result["created_from_authoritative_commit"] = (
            graph_result.created_from_authoritative_source
        )
    else:
        result.update(
            {
                "source_kind": graph_result.source_kind,
                "source_revision": graph_result.source_revision,
                "source_authority": graph_result.source_authority,
                "created_from_authoritative_source": (
                    graph_result.created_from_authoritative_source
                ),
            }
        )
    return result
