"""Lossless term-block research trial, isolated hosted PostgreSQL only."""
from __future__ import annotations

import json
import os
import statistics
import time
from pathlib import Path
from typing import Any

from psycopg import sql
from psycopg.types.json import Jsonb
from verify import compare_case, prepare

HERE = Path(__file__).resolve().parent
POSTINGS = "rs_postings_candidate.postings"
INSERT_AT = "stats AS MATERIALIZED ("
EXPAND = """
query_terms AS MATERIALIZED (
 SELECT DISTINCT t.term COLLATE "C" AS term
 FROM q CROSS JOIN LATERAL jsonb_array_elements_text(q.terms) AS t(term)
),
trial_postings AS MATERIALIZED (
 SELECT b.term,p.doc,p.field,p.positions
 FROM query_terms t JOIN pg_temp.rs_packed_trial b ON b.term=t.term
 CROSS JOIN LATERAL jsonb_to_recordset(b.payload)
 AS p(doc bigint,field smallint,positions integer[])
),
"""
UNPACK = """SELECT b.term,p.doc,p.field,p.positions FROM pg_temp.rs_packed_trial b
 CROSS JOIN LATERAL jsonb_to_recordset(b.payload)
 AS p(doc bigint,field smallint,positions integer[])"""


def packed_statement(canonical: str) -> str:
    if canonical.count(INSERT_AT) != 1 or canonical.count(POSTINGS) != 3:
        raise ValueError("unexpected canonical scorer shape")
    return canonical.replace(POSTINGS, "trial_postings").replace(INSERT_AT, EXPAND + INSERT_AT)


def statement(text: str, schema: str):
    return sql.SQL(text.replace("rs_postings_candidate", "{schema}").replace(
        "convert_from(decode(:'phrases_hex','hex'),'UTF8')::jsonb", "%s::jsonb"
    ).replace(":'mode'", "%s")).format(schema=sql.Identifier(schema))


def _build(conn, original):
    conn.execute(sql.SQL("""
        CREATE TEMP TABLE rs_packed_trial ON COMMIT DROP AS
        SELECT term,block,jsonb_agg(jsonb_build_object(
            'doc',doc,'field',field,'positions',positions) ORDER BY doc,field) AS payload
        FROM (SELECT *, (row_number() OVER (PARTITION BY term ORDER BY doc,field)-1)/128 AS block
              FROM {}) AS numbered
        GROUP BY term,block
    """).format(original))
    conn.execute("ALTER TABLE pg_temp.rs_packed_trial ADD PRIMARY KEY(term,block)")
    conn.execute("ANALYZE pg_temp.rs_packed_trial")
    unpacked = sql.SQL(UNPACK)
    mismatch = conn.execute(sql.SQL("""
        SELECT EXISTS (
          (SELECT term,doc,field,positions FROM {} EXCEPT ALL {})
          UNION ALL
          ({} EXCEPT ALL SELECT term,doc,field,positions FROM {})
        )
    """).format(original, unpacked, unpacked, original)).fetchone()
    if mismatch != (False,):
        raise AssertionError("packed postings roundtrip differs")


def _timed(conn, query, control):
    start = time.perf_counter_ns()
    row = conn.execute(query, (Jsonb(control["phrases"]), control["op"])).fetchone()
    elapsed = (time.perf_counter_ns()-start)/1e6
    if row is None:
        raise AssertionError("missing scorer result")
    return row[0], elapsed


def _measure(conn, schema, controls):
    text = (HERE.parent / "stateless-serving/pg_reader/scorer.sql").read_text()
    queries = [statement(text, schema), statement(packed_statement(text), schema)]
    timings: list[list[float]] = [[], []]
    errors = []
    for repeat in range(2):
        for index, control in enumerate(controls):
            for route in ((0, 1) if (index+repeat)%2 == 0 else (1, 0)):
                actual, elapsed = _timed(conn, queries[route], control)
                errors.append(compare_case(control, actual, index))
                timings[route].append(elapsed)
    def summary(values):
        return {"median_ms": statistics.median(values), "p95_ms": sorted(values)[
            (95*len(values)+99)//100-1], "queries": len(values)}
    return {"controls": len(controls), "max_abs_error": max(errors),
            "baseline": summary(timings[0]), "packed": summary(timings[1])}


def _row(conn, query, params=()):
    row = conn.execute(query, params).fetchone()
    if row is None:
        raise AssertionError("missing measurement")
    return row


def fixture_target(info, expected_port: str) -> bool:
    # Docker maps a local client socket to a non-loopback container address.
    return (info.host == info.hostaddr == "127.0.0.1"
            and str(info.port) == expected_port
            and info.dbname == "repo_search_ci" and info.user == "postgres")


def verify_packed_trial(conn, schema: str, work: Path) -> dict[str, Any]:
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"):
        raise RuntimeError("hosted disposable fixture only")
    if (not fixture_target(conn.info, os.environ["PGPORT"])
            or _row(conn, "SELECT current_database(),current_user") != ("repo_search_ci", "postgres")):
        raise RuntimeError("unexpected fixture target")
    controls_dir = work / "packed-controls"
    controls_dir.mkdir()
    prepare(work/"split/search.sqlite", controls_dir, extra_controls=[
        (["by simp"], "OR"), (["theorem", "by simp"], "AND"),
        (["by simp", "readBytesLE"], "OR"), (["by by"], "OR"),
        (["nonnegative mu"], "OR"), (["theorem symmetric"], "OR"),
    ])
    controls = json.loads((controls_dir/"baseline.json").read_text())["controls"]
    phrase_nonempty = sum(c["count"]>0 and any(len(p)>1 for p in c["phrases"]) for c in controls)
    if not phrase_nonempty:
        raise AssertionError("nonempty phrase witness required")
    original = sql.Identifier(schema, "postings")
    with conn.transaction():
        conn.execute("SET LOCAL statement_timeout = '90s'")
        conn.execute("SET LOCAL search_path = pg_catalog, pg_temp")
        _build(conn, original)
        base_bytes, rows = _row(conn, sql.SQL(
            "SELECT pg_total_relation_size({}::regclass),count(*) FROM {}").format(
                sql.Literal(schema+".postings"), original))
        packed_bytes, blocks = _row(conn, "SELECT pg_total_relation_size('pg_temp.rs_packed_trial'::regclass),"
                                   "count(*) FROM pg_temp.rs_packed_trial")
        other = _row(conn, "SELECT sum(pg_total_relation_size(c.oid)) FROM pg_class c JOIN pg_namespace n"
                     " ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relkind='r' AND c.relname<>'postings'",
                     (schema,))[0]
        report = _measure(conn, schema, controls)
    return {**report, "roundtrip": True, "phrase_nonempty": phrase_nonempty,
            "rows": rows, "blocks": blocks, "baseline_bytes": base_bytes,
            "packed_bytes": packed_bytes, "other_bytes": int(other)}
