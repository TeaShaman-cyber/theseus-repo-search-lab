"""Opt-in native lexical projection; exact lookup and provenance stay shared."""
import math
import re
from typing import Any

from psycopg import Connection, sql

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.pg_generation import generation_schema

INDEX = "fts_docs_idx"
VERSION = "1.18.5"
# pg_get_expr under the reader's fixed pg_catalog search_path.
EXPRESSION = ("rs_native_fts.to_ftsdoc('simple'::regconfig, "
              "translate(((COALESCE(declaration_hint, ''::text) || ' '::text) || text), "
              "'./'::text, '  '::text))")
INDEX_READY = """
SELECT i.indisvalid AND i.indisready AND i.indislive
    AND NOT i.indisunique AND i.indpred IS NULL
    AND i.indnkeyatts=1 AND i.indnatts=1 AND i.indkey[0]=0
    AND am.amname='fts' AND idx.reloptions @> ARRAY['positions=on']
    AND pg_get_expr(i.indexprs,i.indrelid)=%s
    AND EXISTS (SELECT 1 FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace
                WHERE e.extname='pg_fts' AND e.extversion=%s AND n.nspname='rs_native_fts')
FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
JOIN pg_am am ON am.oid=idx.relam
WHERE i.indrelid=to_regclass(%s) AND i.indexrelid=to_regclass(%s)
"""
READ = """SELECT s.doc,s.id,s.source_revision,s.source_path,
           s.source_start_line,s.source_end_line,s.declaration_hint,s.text,f.score
    FROM {}.rs_native_search_v1(%s,%s) f
    LEFT JOIN {}.sources s ON s.ctid=f.ctid
    ORDER BY f.score DESC,s.source_path COLLATE "C",s.source_start_line,s.doc"""


def require_native_index(conn: Connection[Any], identity: str) -> str:
    schema = generation_schema(identity)
    index = schema+"."+INDEX
    if conn.execute(INDEX_READY,(EXPRESSION,VERSION,schema+".sources",index)).fetchone() != (True,):
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY","native lexical index unavailable or incompatible")
    return index


def native_query(terms: list[str], operator: str, count: int) -> str:
    # search_connection supplies Unicode word tokens, never native query syntax.
    if (operator not in ("AND","OR") or type(count) is not int or not 1<=count<=50
            or not terms or any(not re.fullmatch(r"\w+",t) for t in terms)):
        raise ValueError("invalid native lexical query")
    return (" & " if operator=="AND" else " | ").join('"'+term+'"' for term in terms)


def native_ranked_hydrated(conn: Connection[Any], identity: str, terms: list[str],
                           operator: str, count: int) -> list[tuple[Any,...]]:
    query = native_query(terms,operator,count)
    require_native_index(conn,identity)
    schema = sql.Identifier(generation_schema(identity))
    rows = conn.execute(sql.SQL(READ).format(schema,schema),(query,count)).fetchall()
    scores = [row[-1] for row in rows]
    if (len(rows)>count or len({row[0] for row in rows})!=len(rows)
            or any(row[0] is None or row[1] is None for row in rows)
            or any(not math.isfinite(score) or score<0 for score in scores)
            or scores!=sorted(scores,reverse=True)):
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY","invalid native ranked rows")
    # Positive corpus-statistic BM25 is returned by fts_search; existing
    # SearchHit scores use smaller-is-better. CTIDs never leave this snapshot.
    return [(*row[1:-1],-float(row[-1])) for row in rows]
