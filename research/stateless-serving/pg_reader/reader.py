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

from .lookup_contract import LOCAL_SUFFIX, SUFFIX_STATEMENT
from .lookup_contract import LOOKUPS as _LOOKUPS
from .native_fts import native_ranked_hydrated
from .observations import pg_failure

HERE = Path(__file__).resolve().parent


class LookupConnection:
    """Private adapter for the existing exact lookup and binding helpers."""
    def __init__(self, conn: Connection[Any], meta: dict[str, str], columns: dict[str, set[str]],
                 *, indexed_suffix: bool = False):
        self._conn = conn
        self._meta = meta
        self._columns = columns
        self._indexed_suffix = indexed_suffix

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
        translated = (LOCAL_SUFFIX if self._indexed_suffix and statement == SUFFIX_STATEMENT
                      else _LOOKUPS.get(statement))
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


def _ranked_statement(*, keys_only: bool = False, indexed_phrase: bool = False):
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
    # Remote FDW reads need the bounded materialized candidate set; a local
    # physical postings table can use its (term, doc, field) primary index.
    if not indexed_phrase:
        prefix = prefix.replace("FROM postings next", "FROM candidate_postings next")
    if indexed_phrase:
        # Physical local tables can use the term/doc/field index directly.
        prefix = prefix.replace("candidate_postings AS MATERIALIZED",
                                "candidate_postings AS NOT MATERIALIZED")
    # Original SQLite tie order is rowid when path and line also tie.
    if keys_only and indexed_phrase:
        # Keep every score tie at the K boundary before reading source sort
        # keys. Limiting to K documents here would change tie membership.
        return prefix + """
          , bound AS MATERIALIZED (SELECT %s::integer AS k),
          top_scores AS MATERIALIZED (
            SELECT doc,score FROM ranked ORDER BY score
            FETCH FIRST (SELECT k FROM bound) ROWS WITH TIES
          )
          SELECT s.doc,r.score,s.source_path,s.source_start_line
          FROM top_scores r JOIN sources s USING(doc)
          ORDER BY r.score,s.source_path COLLATE "C",s.source_start_line,s.doc
          LIMIT (SELECT k FROM bound)
        """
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
                    count: int, *, indexed_phrase: bool = False) -> list[tuple[Any, ...]]:
    """Rank narrow keys, then hydrate only selected rows in the same snapshot."""
    if operator not in ("AND", "OR") or not 1 <= count <= 50:
        raise ValueError("invalid ranked query bounds")
    keys = conn.execute(sql.SQL(_ranked_statement(keys_only=True, indexed_phrase=indexed_phrase)),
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
def open_generation(conn: Connection[Any], item: AcceptedCorpus, identity: str, *, deadline=None,
                    indexed_suffix: bool = False):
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
            yield LookupConnection(conn, meta, columns, indexed_suffix=indexed_suffix), provenance
    except Error as exc:
        raise pg_failure(exc, "QUERY") from None


def search_generation(conn: Connection[Any], item: AcceptedCorpus, identity: str, query: str,
                      *, limit: int = 10, mode: SearchMode = "discovery", deadline=None, indexed_phrase: bool = False,
                      native_fts: bool = False) -> list[SearchHit]:
    if not 1 <= limit <= 50 or not 1 <= len(query) <= 512 or mode not in ("discovery", "evidence"):
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "invalid search bounds")
    with open_generation(conn, item, identity, deadline=deadline, indexed_suffix=indexed_phrase) as (lookup, provenance):
        if indexed_phrase:
            # Avoid per-corpus compilation overhead on the small local VM.
            # Transaction-local: no change to remote FDW or server defaults.
            conn.execute("SET LOCAL jit=off")

        def lexical(terms: list[str], operator: str, count: int):
            if native_fts:
                with observe("postgres.query"):
                    return native_ranked_hydrated(conn,identity,terms,operator,count)
            with closing(sqlite3.connect(":memory:")) as tokenizer:
                phrases = tokenize_phrases(tokenizer, terms)
            with observe("postgres.query"):
                return ranked_hydrated(conn, phrases, operator, count, indexed_phrase=indexed_phrase)

        return search_connection(lookup, query, limit=limit, mode=mode,
                                 provenance=provenance, lexical_reader=lexical)
