"""Disposable PostgreSQL17 runner experiment; never selects a live catalog."""
import json
import math
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

CASES = (
    (("theorem",), "OR"),
    (("monotone", "Boolean", "function"), "OR"),
    (("monotone", "Boolean", "function"), "AND"),
    (("monotone Boolean function",), "AND"),
    (("Fermat", "prime"), "AND"),
    (("Poincare", "manifold"), "OR"),
    (("amortizedCost",), "OR"),
    (("Nat.add_assoc",), "OR"),
    (("insertion_sort",), "OR"),
    (("ℕ", "α"), "OR"),
    (("theorem", "theorem"), "OR"),
    (("zzzz_no_hit_401",), "OR"),
    (("Nat Prime",), "AND"),
    (("Chapter17 amortizedCost",), "AND"),
)


def fts_query(terms, op):
    if op not in ("AND", "OR") or not terms or any('"' in t or not t for t in terms):
        raise ValueError("invalid pilot query")
    return (" & " if op == "AND" else " | ").join('"' + t + '"' for t in terms)


def normalize_terms(terms):
    return tuple(term.replace(".", " ") for term in terms)


def interleave(engines):
    return [*engines, *reversed(engines)]


def index_scores_valid(rows):
    scores = [row[1] for row in rows]
    return (len({row[0] for row in rows}) == len(rows)
            and all(math.isfinite(score) and score >= 0 for score in scores)
            and scores == sorted(scores, reverse=True))


def main():
    import psycopg
    from materialize import _apply, _copy_in, layout_files, stage_manifest
    from pg_reader.reader import _ranked_statement, _runtime_terms
    from prepare_accepted import prepare_accepted
    from psycopg.types.json import Jsonb

    from theseus_repo_search.pg_postings import tokenize_phrases

    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise RuntimeError("hosted disposable fixture only")
    root = Path(__file__).resolve().parents[2]
    work = Path.cwd()
    source = os.environ["SOURCE_ID"]
    item = prepare_accepted(root, work, source)
    stage = work / "stage"
    manifest = stage_manifest(stage, item)
    with psycopg.connect(host="127.0.0.1", port=os.environ["PGPORT"],
                         dbname="repo_search_ci", user="postgres",
                         password=os.environ["PGPASSWORD"], autocommit=True,
                         prepare_threshold=None) as conn:
        version = conn.execute("SHOW server_version_num").fetchone()[0]
        if not version.startswith("17"):
            raise ValueError("expected PostgreSQL17")
        conn.execute("SET statement_timeout='120s'")
        conn.execute("SET work_mem='2MB'")
        conn.execute("SET maintenance_work_mem='64MB'")
        conn.execute("SET jit=off")
        conn.execute("CREATE EXTENSION pg_fts VERSION '1.18.5'")
        t = time.monotonic()
        schema, finish = layout_files(item)
        with conn.transaction():
            _apply(conn, schema, "pilot")
            _copy_in(conn, stage, "pilot")
            _apply(conn, finish, "pilot")
        conn.execute("SET search_path=pilot,public,pg_catalog")
        conn.execute("VACUUM ANALYZE")
        build_bm25 = time.monotonic() - t
        # Both candidates use the same concatenated fields. No pre-ranking LIMIT.
        # This may admit cross-field phrases: measure separately, not parity.
        t = time.monotonic()
        conn.execute("""CREATE TABLE gin_docs AS SELECT doc,
          to_tsvector('simple',replace(coalesce(declaration_hint,'') || ' ' || text,'.',' ')) AS vec
          FROM sources""")
        conn.execute("CREATE INDEX gin_docs_idx ON gin_docs USING gin(vec) WITH (fastupdate=off)")
        conn.execute("VACUUM ANALYZE gin_docs")
        build_gin = time.monotonic() - t
        t = time.monotonic()
        conn.execute("""CREATE INDEX fts_docs_idx ON sources
          USING fts (to_ftsdoc('simple',replace(coalesce(declaration_hint,'') || ' ' || text,'.',' ')))
          WITH (positions=on)""")
        conn.execute("ANALYZE sources")
        build_fts = time.monotonic() - t
        sizes = dict(conn.execute("""SELECT x,pg_total_relation_size(x::regclass)
            FROM unnest(ARRAY['postings','lengths','sources','gin_docs','fts_docs_idx']) x"""))
        print(json.dumps({"kind":"inventory","source":source,"manifest":manifest,
                          "pg_version":version,"build_s":[build_bm25,build_gin,build_fts],
                          "sizes":sizes,"docs":conn.execute("SELECT count(*) FROM sources").fetchone()[0],
                          "normalization":"split-dot-v1",
                          "extension":conn.execute("SELECT extversion FROM pg_extension WHERE extname='pg_fts'").fetchone()[0]}), flush=True)
        expr = "to_ftsdoc('simple',replace(coalesce(declaration_hint,'') || ' ' || text,'.',' '))"
        with closing(sqlite3.connect(":memory:")) as tokenizer:
            for terms, op in CASES:
                phrases = tokenize_phrases(tokenizer, terms)
                # All cases contain at least one tokenizer term. Keep explicit
                # phrase/AND/OR operations; do not silently flatten phrases.
                if any(not p for p in phrases):
                    print(json.dumps({"kind":"unsupported","terms":terms,"op":op}), flush=True)
                    continue
                normalized = normalize_terms(terms)
                q = conn.execute("SELECT " + (" && " if op == "AND" else " || ").join(
                    "phraseto_tsquery('simple',%s)" for _ in normalized), normalized).fetchone()[0]
                fq = fts_query(normalized, op)
                baseline = _ranked_statement(keys_only=True, indexed_phrase=True)
                # Rank and fetch doc keys only. Late hydration is common to all.
                gin = """SELECT doc,-ts_rank_cd(vec,%s::tsquery,32) AS score
                         FROM gin_docs WHERE vec @@ %s::tsquery ORDER BY score,doc LIMIT 20"""
                fts = ("SELECT doc," + expr + " <=> to_ftsquery('simple',%s) AS score FROM sources "
                       "WHERE " + expr + " @@@ to_ftsquery('simple',%s) ORDER BY score LIMIT 20")
                # fts_search exposes the actual index BM25. CTIDs are resolved
                # within one statement/snapshot; never persist them as IDs.
                api = """SELECT s.doc, f.score
                    FROM fts_search('pilot.fts_docs_idx'::regclass,
                                    to_ftsquery('simple',%s),20) f
                    JOIN sources s ON s.ctid=f.ctid
                    ORDER BY f.score DESC,s.doc"""
                statements = {"bm25": (baseline,(Jsonb(phrases),_runtime_terms(phrases),op,20)),
                              "gin": (gin,(q,q)), "fts": (fts,(fq,fq)),
                              "fts_api": (api,(fq,))}
                for engine in interleave(tuple(statements)):
                    statement, params = statements[engine]
                    try:
                        t = time.monotonic()
                        plan = conn.execute("EXPLAIN (ANALYZE,BUFFERS,TIMING OFF,FORMAT JSON) " +
                                            statement,params).fetchone()[0][0]
                        rows = conn.execute(statement,params).fetchall()
                        wall = time.monotonic()-t
                        if engine == "fts_api" and (len(rows)>20 or not index_scores_valid(rows)):
                            raise ValueError("invalid index score rows")
                        docs = [r[0] for r in rows]
                        bound = dict(conn.execute("SELECT doc,id FROM sources WHERE doc=ANY(%s::bigint[])",(docs,)))
                        if len(bound) != len(docs):
                            raise ValueError("document key hydration mismatch")
                        print(json.dumps({"kind":"query","source":source,"engine":engine,
                                          "terms":terms,"op":op,"elapsed_ms":plan["Execution Time"],
                                          "paired_wall_ms":wall*1000,"ids":[bound[d] for d in docs],
                                          "scores":[float(r[1]) for r in rows],"plan":plan["Plan"]}),flush=True)
                    except psycopg.Error as exc:
                        print(json.dumps({"kind":"error","source":source,"engine":engine,
                                          "terms":terms,"op":op,"sqlstate":exc.sqlstate}),flush=True)


        # Compare membership separately from top-K ranking. Small result sets
        # are fully enumerated; broad controls retain counts only.
        with closing(sqlite3.connect((work / "split/search.sqlite").as_uri() +
                                     "?mode=ro&immutable=1", uri=True)) as ref:
            for terms, op in CASES:
                reference_query = (" " + op + " ").join(
                    '"' + term.replace('"', '""') + '"' for term in terms)
                normalized = normalize_terms(terms)
                q = conn.execute("SELECT " + (" && " if op == "AND" else " || ").join(
                    "phraseto_tsquery('simple',%s)" for _ in normalized), normalized).fetchone()[0]
                fq = fts_query(normalized, op)
                ref_sql = "FROM sources_fts JOIN sources s ON s.rowid=sources_fts.rowid WHERE sources_fts MATCH ?"
                gin_sql = "FROM gin_docs g JOIN sources s USING(doc) WHERE g.vec @@ %s::tsquery"
                fts_sql = "FROM sources s WHERE " + expr + " @@@ to_ftsquery('simple',%s)"
                counts = [ref.execute("SELECT count(*) " + ref_sql,(reference_query,)).fetchone()[0],
                          conn.execute("SELECT count(*) " + gin_sql,(q,)).fetchone()[0],
                          conn.execute("SELECT count(*) " + fts_sql,(fq,)).fetchone()[0]]
                result = {"kind":"membership","source":source,"terms":terms,"op":op,
                          "counts":dict(zip(("sqlite","gin","fts"),counts,strict=True))}
                if max(counts) <= 100 or counts[0] != counts[2]:
                    reference = {r[0] for r in ref.execute("SELECT s.id " + ref_sql,(reference_query,))}
                    for name, stmt, param in (("gin",gin_sql,q),("fts",fts_sql,fq)):
                        actual = {r[0] for r in conn.execute("SELECT s.id " + stmt,(param,))}
                        result[name] = {"missing":sorted(reference-actual),"extra":sorted(actual-reference)}
                print(json.dumps(result),flush=True)
                # Independent exhaustive heap-side BM25 uses the index's N,
                # avgdl and df, but exact rather than quantized document lengths.
                # This is deliberately separate from measured top-k latency.
                stats = """WITH st AS MATERIALIZED (
                    SELECT ndocs,avgdl,fts_index_df('pilot.fts_docs_idx'::regclass,
                          to_ftsquery('simple',%s)) AS dfs
                    FROM fts_index_stats('pilot.fts_docs_idx'::regclass)
                ) """
                score_expr = "fts_bm25(" + expr + ",to_ftsquery('simple',%s),st.ndocs,st.avgdl,st.dfs)"
                ref_rank = (stats + "SELECT s.doc," + score_expr + " AS score "
                            "FROM sources s CROSS JOIN st WHERE " + expr +
                            " @@@ to_ftsquery('simple',%s) ORDER BY score DESC,s.doc LIMIT 20")
                expected = conn.execute(ref_rank,(fq,fq,fq)).fetchall()
                actual = conn.execute(api,(fq,)).fetchall()
                kth = float(expected[-1][1]) if expected else None
                scored = conn.execute(
                    stats + "SELECT doc," + score_expr +
                    " FROM sources CROSS JOIN st WHERE doc=ANY(%s::bigint[])",
                    (fq,fq,[r[0] for r in actual])).fetchall()
                errors = [abs(float(score)-float(dict(scored)[doc])) for doc,score in actual]
                below = sum(float(score) < kth*0.99-1e-9 for _,score in scored) if kth is not None else 0
                print(json.dumps({"kind":"score_check","source":source,"terms":terms,"op":op,
                                  "index_rows":len(actual),"reference_rows":len(expected),
                                  "reference_kth":kth,"below_reference_1pct":below,
                                  "max_abs_error":max(errors,default=0),
                                  "index_order_valid":index_scores_valid(actual),
                                  "overlap":len({r[0] for r in actual}&{r[0] for r in expected})}),flush=True)

if __name__ == "__main__":
    main()
