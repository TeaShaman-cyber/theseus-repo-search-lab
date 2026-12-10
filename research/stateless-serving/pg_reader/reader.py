"""Catalog-pinned PostgreSQL lexical read candidate.

Only repository-owned lookup statements are supported. Query values are
bound, not interpreted as SQL. The caller supplies the authorized connection
and independently accepted generation pin. No cloud configuration here.
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from psycopg import Connection, Error, sql
from psycopg.types.json import Jsonb

from theseus_repo_search.accepted_catalog import AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.pg_generation import generation_id, generation_schema
from theseus_repo_search.pg_postings import tokenize_phrases
from theseus_repo_search.projection import _validate_projection_metadata
from theseus_repo_search.query_stage_events import measured, observe
from theseus_repo_search.retrieval import SearchHit, SearchMode, search_connection
from theseus_repo_search.turso_query import ReadCursor

from .observations import pg_failure

HERE = Path(__file__).resolve().parent
_FIELDS = "id, source_revision, source_path, source_start_line, source_end_line, declaration_hint, text"
_ASCII_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_ASCII_LOWER = "abcdefghijklmnopqrstuvwxyz"
# Match SQLite LIKE's ASCII-only case folding, including literal backslashes.
_SUFFIX = ("translate(id, '" + _ASCII_UPPER + "', '" + _ASCII_LOWER +
           "') COLLATE \"C\" LIKE translate(%s, '" + _ASCII_UPPER + "', '" +
           _ASCII_LOWER + "') ESCAPE ''")


def _lookup_statements() -> dict[str, str]:
    result = {
        "SELECT count(*) FROM nodes": "SELECT count(*) FROM nodes",
        ("SELECT n.id,n.kind,p.kind,n.source_path FROM nodes n "
         "LEFT JOIN nodes p ON p.id=substr(n.id,1,length(n.id)-length(n.name)-1) "
         "AND substr(n.id,-length(n.name)-1)='.'||n.name "
         "ORDER BY n.id LIMIT 2000 OFFSET ?"):
            ("SELECT n.id,n.kind,p.kind,n.source_path FROM nodes n "
             "LEFT JOIN nodes p ON p.id=substr(n.id,1,length(n.id)-length(n.name)-1) "
             "AND right(n.id,length(n.name)+1)='.'||n.name "
             'ORDER BY n.id COLLATE "C" LIMIT 2000 OFFSET %s'),
        "SELECT id FROM nodes WHERE id = ?": "SELECT id FROM nodes WHERE id = %s",
        "SELECT id FROM nodes WHERE id LIKE ? ORDER BY id":
            'SELECT id FROM nodes WHERE ' + _SUFFIX + ' ORDER BY id COLLATE "C"',
        "SELECT id FROM nodes WHERE name = ? ORDER BY id":
            'SELECT id FROM nodes WHERE name = %s ORDER BY id COLLATE "C"',
        "SELECT id, name, source_path, source_start_line, source_end_line, source_revision, module FROM nodes WHERE id = ?":
            "SELECT id, name, source_path, source_start_line, source_end_line, source_revision, module FROM nodes WHERE id = %s",
    }
    result.update({
        "SELECT id FROM nodes WHERE id LIKE ? OR name = ? ORDER BY id":
            'SELECT id FROM nodes WHERE ' + _SUFFIX + ' OR name = %s ORDER BY id COLLATE "C"',
        "SELECT id FROM nodes WHERE name = ? OR id LIKE ? ESCAPE '^' ORDER BY id":
            'SELECT id FROM nodes WHERE name = %s OR ' + _SUFFIX.replace("ESCAPE ''", "ESCAPE '^'") + ' ORDER BY id COLLATE "C"',
        "SELECT id, source_commit, source_path, source_start_line, source_end_line, declaration_hint, text, content_sha256 FROM sources WHERE id = ?":
            "SELECT id, source_revision, source_path, source_start_line, source_end_line, declaration_hint, text, content_sha256 FROM sources WHERE id = %s",
    })
    for predicate in (
        "source_path = ? AND source_start_line = ? AND source_end_line = ? AND declaration_hint IN (?, ?)",
        "source_path = ? AND source_start_line <= ? AND source_end_line >= ?",
        "source_path = ?",
        "source_path = ? AND declaration_hint = ?",
    ):
        query = (f"SELECT {_FIELDS} FROM sources WHERE id = "
                 "(SELECT CASE WHEN count(*) = 1 THEN min(id) END FROM "
                 f"(SELECT id FROM sources WHERE {predicate} LIMIT 2))")
        result[query] = query.replace("?", "%s")
    for size in range(1, 51):
        marks = ",".join("?" for _ in range(size))
        for query in (
            ("SELECT id, name, source_path, source_start_line, source_end_line FROM nodes "
             f"WHERE name IN ({marks}) ORDER BY id"),
            ("SELECT id, name, source_path, source_start_line, source_end_line FROM nodes "
             f"WHERE name IN ({marks}) OR id IN ({marks}) ORDER BY id"),
            ("SELECT id, source_path, source_start_line, source_end_line "
             f"FROM nodes WHERE id IN ({marks}) ORDER BY id"),
        ):
            result[query] = query.replace("?", "%s").replace("ORDER BY id", 'ORDER BY id COLLATE "C"')
    # Exact legacy templates only; no caller-provided SQL substitution.
    result.update({k.replace("source_revision", "source_commit"): v
                   for k, v in tuple(result.items()) if "source_revision" in k})
    return result


_LOOKUPS = _lookup_statements()


class LookupConnection:
    """Private adapter for the existing exact lookup and binding helpers."""
    def __init__(self, conn: Connection[Any], meta: dict[str, str], columns: dict[str, set[str]]):
        self._conn = conn
        self._meta = meta
        self._columns = columns

    def execute(self, statement: str, parameters: tuple[object, ...] = (), /):
        if not parameters:
            if statement == "SELECT key, value FROM meta":
                return ReadCursor(sorted(self._meta.items()))
            if statement == "SELECT value FROM meta WHERE key = 'artifact_identity'":
                return ReadCursor([(self._meta["artifact_identity"],)])
            for table, columns in self._columns.items():
                if statement == f"PRAGMA table_info({table})":
                    # Existing provenance validator consumes only column name.
                    return ReadCursor([(index, name) for index, name in enumerate(sorted(columns))])
        translated = _LOOKUPS.get(statement)
        if translated is None:
            raise RepoSearchError("BLOCKED_QUERY_PROFILE", "unsupported PostgreSQL lookup")
        with observe("postgres.query"):
            return self._conn.execute(sql.SQL(translated), parameters)


@measured("postgres.identity")
def _identity(conn: Connection[Any], schema: str, item: AcceptedCorpus, identity: str):
    query = sql.SQL("""
      SELECT r.generation_id, r.manifest, r.status,
        (SELECT jsonb_object_agg(key,value) FROM {}.meta),
        ARRAY(SELECT attname::text FROM pg_attribute
              WHERE attrelid=to_regclass(%s) AND attnum>0 AND NOT attisdropped),
        ARRAY(SELECT attname::text FROM pg_attribute
              WHERE attrelid=to_regclass(%s) AND attnum>0 AND NOT attisdropped)
      FROM {}.generation_receipt r
    """).format(sql.Identifier(schema), sql.Identifier(schema))
    rows = conn.execute(query, (schema + ".nodes", schema + ".sources")).fetchall()
    if len(rows) != 1:
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "invalid generation receipt")
    stored, manifest, status, meta, nodes, sources = rows[0]
    if (not isinstance(manifest, dict) or not isinstance(meta, dict)
            or stored != identity or generation_id(manifest) != identity or status != "VERIFIED"
            or item.split_projection_sha256 is None
            or manifest.get("source_id") != item.source_id
            or manifest.get("artifact_identity") != item.artifact_identity
            or manifest.get("split_pin") != item.split_projection_sha256
            or manifest.get("profile") != "repo-search-postings-generation-v1"
            or meta.get("artifact_identity") != item.artifact_identity
            or meta.get("projection_profile") != "repo-search-split-v1"
            or meta.get("split_projection_sha256") != item.split_projection_sha256):
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "generation identity mismatch")
    node_columns, source_columns = set(nodes), set(sources)
    if any("source_revision" not in cols or "source_commit" in cols
           for cols in (node_columns, source_columns)):
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "invalid normalized revision columns")
    if "artifact_schema" not in meta:
        # The exporter deliberately normalizes the legacy Git physical column.
        node_columns = (node_columns - {"source_revision"}) | {"source_commit"}
        source_columns = (source_columns - {"source_revision"}) | {"source_commit"}
    logical = _validate_projection_metadata(meta, node_columns, source_columns)
    return logical, meta, {"nodes": node_columns, "sources": source_columns}


def _runtime_terms(phrases: list[list[str]]) -> list[str]:
    return list(dict.fromkeys(term for phrase in phrases for term in phrase))


def _ranked_statement(*, keys_only: bool = False):
    text = (HERE / "scorer.sql").read_text(encoding="utf-8")
    prefix, marker, _ = text.partition(",\ntop_hits AS (")
    if not marker:
        raise ValueError("unexpected checked-in scorer template")
    prefix = prefix.replace("convert_from(decode(:'phrases_hex','hex'),'UTF8')::jsonb", "%s::jsonb")
    prefix = prefix.replace(":'mode'", "%s").replace("rs_postings_candidate.", "")
    candidate = """candidate_postings AS MATERIALIZED (
 SELECT term,doc,field,positions FROM postings WHERE term = ANY(%s::text[])
),
"""
    prefix = prefix.replace("),\nstats AS MATERIALIZED (",
                            "),\n" + candidate + "stats AS MATERIALIZED (")
    prefix = prefix.replace("JOIN postings p", "JOIN candidate_postings p")
    prefix = prefix.replace("FROM postings next", "FROM candidate_postings next")
    # Original SQLite tie order is rowid when path and line also tie.
    if keys_only:
        return prefix + """
          SELECT s.doc,r.score,s.source_path,s.source_start_line
          FROM ranked r JOIN sources s USING(doc)
          ORDER BY r.score,s.source_path COLLATE "C",s.source_start_line,s.doc LIMIT %s
        """
    return prefix + """
      SELECT s.id,s.source_revision,s.source_path,s.source_start_line,
             s.source_end_line,s.declaration_hint,s.text,r.score
      FROM ranked r JOIN sources s USING(doc)
      ORDER BY r.score,s.source_path COLLATE "C",s.source_start_line,s.doc LIMIT %s
    """


def ranked_hydrated(conn: Connection[Any], phrases: list[list[str]], operator: str,
                    count: int) -> list[tuple[Any, ...]]:
    """Candidate: narrow ranking, then hydrate only selected rows in the same snapshot."""
    if operator not in ("AND", "OR") or not 1 <= count <= 50:
        raise ValueError("invalid ranked query bounds")
    keys = conn.execute(sql.SQL(_ranked_statement(keys_only=True)),
                        (Jsonb(phrases), _runtime_terms(phrases), operator, count)).fetchall()
    if not keys:
        return []
    ids = [row[0] for row in keys]
    if len(ids) > count or len(set(ids)) != len(ids):
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "invalid ranked document keys")
    rows = conn.execute(sql.SQL("""
        SELECT doc,id,source_revision,source_path,source_start_line,source_end_line,declaration_hint,text
        FROM sources WHERE doc = ANY(%s::bigint[])
    """), (ids,)).fetchall()
    by_doc = {row[0]: row for row in rows}
    if len(rows) != len(ids) or set(by_doc) != set(ids):
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "ranked document hydration mismatch")
    result = []
    for doc, score, path, line in keys:
        row = by_doc[doc]
        if (row[3], row[4]) != (path, line):
            raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "ranked document binding mismatch")
        result.append((*row[1:], score))
    return result


@contextmanager
def open_generation(conn: Connection[Any], item: AcceptedCorpus, identity: str, *, deadline=None):
    """One verified read-only snapshot for lexical or graph-context retrieval."""
    if not conn.autocommit:
        raise ValueError("independent autocommit connection required")
    schema = generation_schema(identity)
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            conn.execute("SET LOCAL statement_timeout = '15s'")
            if deadline is not None:
                remaining = int((deadline - time.monotonic()) * 1000)
                if remaining <= 0:
                    raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "PostgreSQL read deadline exhausted",
                                          transport_class="DEADLINE")
                conn.execute("SELECT set_config('transaction_timeout', %s, true)",
                             (f"{remaining}ms",))
            provenance, meta, columns = _identity(conn, schema, item, identity)
            conn.execute(sql.SQL("SET LOCAL search_path = pg_catalog, {}, pg_temp").format(sql.Identifier(schema)))
            yield LookupConnection(conn, meta, columns), provenance
    except Error as exc:
        raise pg_failure(exc, "QUERY") from None


def search_generation(conn: Connection[Any], item: AcceptedCorpus, identity: str, query: str,
                      *, limit: int = 10, mode: SearchMode = "discovery", deadline=None) -> list[SearchHit]:
    if not 1 <= limit <= 50 or not 1 <= len(query) <= 512 or mode not in ("discovery", "evidence"):
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "invalid search bounds")
    with open_generation(conn, item, identity, deadline=deadline) as (lookup, provenance):
        def lexical(terms: list[str], operator: str, count: int):
            with closing(sqlite3.connect(":memory:")) as tokenizer:
                phrases = tokenize_phrases(tokenizer, terms)
            with observe("postgres.query"):
                return conn.execute(
                    sql.SQL(_ranked_statement()),
                    (Jsonb(phrases), _runtime_terms(phrases), operator, count),
                ).fetchall()

        return search_connection(lookup, query, limit=limit, mode=mode,
                                 provenance=provenance, lexical_reader=lexical)
