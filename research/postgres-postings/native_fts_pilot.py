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


def index_hydrated_rows(rows, count):
    if not 1 <= count <= 50 or len(rows) > count or not index_scores_valid(
            [(r[0], r[-1]) for r in rows]):
        raise ValueError("invalid index hydrated rows")
    # SearchHit's existing convention is lower-is-better.
    return [(*r[1:-1], -float(r[-1])) for r in rows]


def prepare_reader_fixture(conn, item, work, *, scoped=False):
    from materialize import materialize
    from physical_indexes import ensure_local_indexes, ensure_native_index
    from psycopg import sql

    baseline = json.loads((work / "baseline.json").read_text())
    receipt = materialize(conn, work / "stage", item, baseline,
                          shared_database_limit=3 * 1024**3)
    schema = receipt["schema"]
    identity = receipt["generation_id"]
    if not isinstance(schema, str) or not isinstance(identity, str):
        raise TypeError("invalid generation receipt types")
    ensure_local_indexes(conn, schema)
    if scoped:
        from pg_reader.native_fts import require_native_index

        from theseus_repo_search.errors import RepoSearchError

        # A missing or wrongly shaped index cannot masquerade as an empty result.
        with conn.transaction(force_rollback=True):
            conn.execute("SET LOCAL search_path = pg_catalog, pg_temp")
            for present in (False,True):
                if present:
                    conn.execute(sql.SQL("CREATE INDEX fts_docs_idx ON {}(doc)").format(
                        sql.Identifier(schema,"sources")))
                try:
                    require_native_index(conn,identity)
                except RepoSearchError as exc:
                    if exc.code != "BLOCKED_PROJECTION_INTEGRITY":
                        raise
                else:
                    raise ValueError("unqualified native index accepted")
        with conn.transaction():
            conn.execute("SET LOCAL search_path = pg_catalog, pg_temp")
            ensure_native_index(conn,identity)
            ensure_native_index(conn,identity)  # idempotent physical build
    else:
        conn.execute(sql.SQL("""
            CREATE INDEX fts_docs_idx ON {}
            USING fts (public.to_ftsdoc('simple',translate(coalesce(declaration_hint,'') || ' ' || text,'./','  ')))
            WITH (positions=on)
        """).format(sql.Identifier(schema,"sources")))
    conn.execute(sql.SQL("VACUUM ANALYZE {}").format(sql.Identifier(schema, "sources")))
    print(json.dumps({"kind":"reader_inventory","source":item.source_id,
                      "generation":receipt,"normalization":"split-dot-slash-v2",
                      "fts_bytes":conn.execute("SELECT pg_relation_size(%s::regclass)",
                                               (schema+".fts_docs_idx",)).fetchone()[0]}),flush=True)

    return schema, identity


def index_read(conn, schema, terms, op, count):
    query = fts_query(tuple(t.replace("."," ").replace("/"," ") for t in terms), op)
    rows = conn.execute("""SELECT s.doc,s.id,s.source_revision,s.source_path,
           s.source_start_line,s.source_end_line,s.declaration_hint,s.text,f.score
        FROM public.fts_search(%s::regclass,public.to_ftsquery('simple',%s),%s) f
        JOIN sources s ON s.ctid=f.ctid
        ORDER BY f.score DESC,s.source_path COLLATE "C",s.source_start_line,s.doc""",
                        (schema+".fts_docs_idx",query,count)).fetchall()
    return index_hydrated_rows(rows,count)


def run_reader_chain(conn, item, work):
    """Same production exact lookup, source binding and generation check; fixture only."""
    from dataclasses import asdict

    from pg_reader.reader import open_generation, ranked_hydrated

    from theseus_repo_search.pg_postings import tokenize_phrases
    from theseus_repo_search.retrieval import SearchHit, SearchMode, search_connection

    schema, identity = prepare_reader_fixture(conn,item,work)

    def indexed(terms,op,count):
        return index_read(conn,schema,terms,op,count)

    def original(terms, op, count):
        with closing(sqlite3.connect(":memory:")) as tokenizer:
            return ranked_hydrated(conn,tokenize_phrases(tokenizer,terms),op,count,indexed_phrase=True)

    controls: list[tuple[str, SearchMode]] = [("theorem","discovery"),("monotone Boolean function","discovery"),
                ("monotone Boolean function","evidence"),("Fermat prime","evidence"),
                ("Poincare manifold","discovery"),("amortizedCost","discovery"),
                ("Nat.add_assoc","evidence"),("ℕ α","discovery"),
                ("zzzz_no_hit_401","discovery")]
    with open_generation(conn,item,identity,indexed_suffix=True) as (_, _provenance):
        exact = conn.execute("""SELECT id FROM nodes WHERE id LIKE 'lean:%%'
            AND source_path IS NOT NULL AND source_start_line IS NOT NULL
            ORDER BY id COLLATE "C" LIMIT 3""").fetchall()
    if not exact:
        raise ValueError("missing exact declaration witness")
    controls.extend((r[0],"evidence") for r in exact)
    for query,mode in controls:
        result: dict[str, list[tuple[list[SearchHit], list[tuple[list[str], str, int]]]]] = {}
        for engine, reader in (("bm25",original),("fts_api",indexed),
                               ("fts_api",indexed),("bm25",original)):
            calls: list[tuple[list[str], str, int]] = []
            def tracked(terms,op,count,*,calls=calls,reader=reader):
                calls.append((terms,op,count))
                return reader(terms,op,count)
            t = time.monotonic_ns()
            with open_generation(conn,item,identity,indexed_suffix=True) as (lookup, provenance):
                conn.execute("SET LOCAL jit=off")
                hits = search_connection(lookup,query,mode=mode,limit=5,
                                         provenance=provenance,lexical_reader=tracked)
            elapsed = (time.monotonic_ns()-t)/1e6
            record = {"kind":"reader_query","source":item.source_id,"engine":engine,
                      "query":query,"mode":mode,"ms":elapsed,"lexical_calls":len(calls),
                      "hits":[asdict(h) for h in hits]}
            # Evidence-grade enum is a string enum; retain provenance and text.
            print(json.dumps(record,ensure_ascii=False),flush=True)
            result.setdefault(engine,[]).append((hits,calls))
        if query.startswith("lean:"):
            first = result["bm25"][0][0]
            if (not first or first[0].match_mode!="exact"
                    or any(hits!=first or calls for runs in result.values() for hits,calls in runs)):
                raise ValueError("exact route changed")
        if result["fts_api"][0][0] != result["fts_api"][1][0]:
            raise ValueError("candidate reader replay mismatch")


def mixed_workload():
    return (("monotone Boolean function","discovery"),("theorem","discovery"),
            ("monotone Boolean function","discovery"),("Fermat prime","evidence"),
            ("Poincare manifold","discovery"),("Nat.add_assoc","evidence"),
            ("zzzz_no_hit_401","discovery"))


def verify_source_witness(conn, hit):
    """Independent immutable SQLite source row readback, not ranking parity."""
    fields = ("source_revision","source_path","source_start_line","source_end_line",
              "declaration_hint","text")
    if hit["source_row_id"] is not None:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(sources)")}
        revision = "source_revision" if "source_revision" in columns else "source_commit"
        row = conn.execute("SELECT " + revision +
            ",source_path,source_start_line,source_end_line,declaration_hint,text "
            "FROM sources WHERE id=?",(hit["source_row_id"],)).fetchone()
        if row != tuple(hit[k] for k in fields):
            raise ValueError("source witness differs")
    if hit["declaration_id"] is not None:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(nodes)")}
        revision = "source_revision" if "source_revision" in columns else "source_commit"
        node = conn.execute("SELECT " + revision + " FROM nodes WHERE id=?",
                            (hit["declaration_id"],)).fetchone()
        if node != (hit["source_revision"],):
            raise ValueError("declaration witness differs")


def run_shared_chain(conn, root, work):
    """Three accepted generations, one memory-capped PG, actual federated reader."""
    from contextlib import contextmanager
    from dataclasses import asdict, replace
    from secrets import token_urlsafe
    from threading import Event, Thread

    from gce_catalog import decode_result, encode_result, routes_for
    from materialize import grant_verified_reader
    from pg_reader.local_session import local_read_session
    from pg_reader.observations import capture_postgres
    from physical_indexes import prepare_native_extension
    from prepare_accepted import prepare_accepted
    from psycopg import sql
    from psycopg.errors import InsufficientPrivilege
    from runtime_postgres import connection_factory, published_reader

    from theseus_repo_search.accepted_catalog import load_accepted_catalog
    from theseus_repo_search.pg_generation import generation_schema

    sources = ("clrs-lean","anthropic-fermats-last-theorem","poincare-proof-endpoints")
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    catalog = replace(catalog,corpora=tuple(x for x in catalog.corpora if x.source_id in sources))
    route_doc = json.loads((root / "research/stateless-serving/gce_catalog_routes.json").read_text())
    route_doc["routes"] = [r for r in route_doc["routes"] if r["source_id"] in sources]
    routes = routes_for(catalog,route_doc)
    document = {"schema":"theseus.repo-search.published-routes.v1",
                "routes":[asdict(route) for route,_ in routes.values()]}
    password = token_urlsafe(32)
    conn.execute(sql.SQL("CREATE ROLE repo_search_reader LOGIN PASSWORD {}").format(sql.Literal(password)))
    conn.execute("CREATE ROLE repo_search_owner NOLOGIN")
    conn.execute("GRANT CREATE ON DATABASE repo_search_ci TO repo_search_owner")
    with conn.transaction():
        prepare_native_extension(conn)
    for source in sources:
        directory = work / source
        directory.mkdir()
        item = prepare_accepted(root,directory,source)
        conn.execute("SET ROLE repo_search_owner")
        try:
            schema,identity = prepare_reader_fixture(conn,item,directory,scoped=True)
            grant_verified_reader(conn,schema)
        finally:
            conn.execute("RESET ROLE")
        if identity != routes[source][0].generation_id:
            raise ValueError("fixture generation differs from published route")

    # Verify the permission inventory without granting the raw API.
    acl = conn.execute("""SELECT
        has_schema_privilege('repo_search_reader','rs_native_fts','USAGE'),
        has_function_privilege('repo_search_reader',
            'rs_native_fts.fts_search(regclass,rs_native_fts.ftsquery,integer)','EXECUTE')
    """).fetchone()
    if acl != (False,False):
        raise ValueError("reader raw extension authority differs")
    for route,_ in routes.values():
        schema = generation_schema(route.generation_id)
        if conn.execute("SELECT has_function_privilege(%s,%s,'EXECUTE')",
                        ("repo_search_reader",schema+".rs_native_search_v1(text,integer)")).fetchone() != (True,):
            raise ValueError("scoped search privilege missing")
    print(json.dumps({"kind":"fixture_role","raw_schema_usage":acl[0],
                      "raw_execute":acl[1],"scoped_execute":True}),flush=True)
    reader_connect = connection_factory({"host":"127.0.0.1","port":int(os.environ["PGPORT"]),
                                  "dbname":"repo_search_ci","user":"repo_search_reader",
                                  "password":password,
                                  "options":"-c work_mem=2MB -c jit=off"})
    @contextmanager
    def connect(route):
        with reader_connect(route) as connection:
            if connection.execute("SELECT current_user,session_user").fetchone() != ("repo_search_reader","repo_search_reader"):
                raise ValueError("unexpected reader role")
            yield connection

    route = next(iter(routes.values()))[0]
    schema = generation_schema(route.generation_id)
    relation = sql.Identifier(schema,"sources")
    scoped_search = sql.SQL("SELECT * FROM {}.rs_native_search_v1(%s,%s)").format(sql.Identifier(schema))
    conn.execute(sql.SQL("REVOKE SELECT ON {} FROM repo_search_reader").format(relation))
    try:
        with connect(route) as connection:
            try:
                connection.execute(scoped_search,('"theorem"',1)).fetchall()
            except InsufficientPrivilege:
                pass
            else:
                raise ValueError("scoped search did not enforce source permission")
    finally:
        conn.execute(sql.SQL("GRANT SELECT ON {} TO repo_search_reader").format(relation))
    print(json.dumps({"kind":"fixture_permission","revoked_source_read":"DENIED",
                      "restored_source_read":True}),flush=True)

    memory = Path(os.environ["PILOT_CGROUP"])
    if int((memory/"memory.max").read_text()) != 1024**3:
        raise ValueError("fixture memory limit differs")

    def snapshot():
        return list(conn.execute("""SELECT blks_read,blks_hit,temp_files,temp_bytes
            FROM pg_stat_database WHERE datname=current_database()""").fetchone())

    for engine in ("bm25","fts_api","fts_api","bm25"):
        for query,mode in mixed_workload():
            options = {"query":query,"mode":mode,"limit":5,"source_id":None,
                       "grouped":False,"prefer_graph":False,
                       "ranking":"coverage" if mode=="discovery" else "local-rank",
                       "snapshot_budget":None}
            before = snapshot()
            samples: list[int] = [int((memory/"memory.current").read_text())]
            stop = Event()
            def sample(*,samples=samples,stop=stop):
                while not stop.is_set():
                    samples.append(int((memory/"memory.current").read_text()))
                    stop.wait(.01)
            thread = Thread(target=sample)
            thread.start()
            t = time.monotonic_ns()
            try:
                # Actual operator-selected serving adapter, no lexical monkeypatch.
                with local_read_session(connect,workers=2) as request_connect, capture_postgres() as cap:
                    reader = published_reader(catalog,document,request_connect,workers=2,indexed_phrase=True,
                                              native_fts=engine=="fts_api")
                    result = reader.search_catalog(catalog,**options)
                payload = encode_result(result,options,cap.receipt())
                decoded = decode_result(catalog,routes,options,payload)
            finally:
                elapsed = (time.monotonic_ns()-t)/1e6
                stop.set()
                thread.join()
            after = snapshot()
            samples.append(int((memory/"memory.current").read_text()))
            if decoded.searched_corpora != 3 or decoded.unavailable_corpora:
                raise ValueError("incomplete fixture coverage")
            for entry in payload["result"]["hits"]:
                db = work / entry["source_id"] / "split/search.sqlite"
                with closing(sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1",uri=True)) as reference:
                    verify_source_witness(reference,entry["hit"])
            print(json.dumps({"kind":"shared_query","engine":engine,"query":query,"mode":mode,
                              "ms":elapsed,"memory_samples":len(samples),
                              "memory_max_sample":max(samples,default=0),
                              "pg_delta":[b-a for a,b in zip(before,after,strict=True)],
                              "receipt":cap.receipt(),"payload":payload},ensure_ascii=False),flush=True)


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
        if os.environ.get("NATIVE_FTS_MODE") != "shared":
            conn.execute("CREATE EXTENSION pg_fts VERSION '1.18.5'")
        if os.environ.get("NATIVE_FTS_MODE") == "math":
            from native_fts_math import run_native_math

            run_native_math(conn)
            return
        if os.environ.get("NATIVE_FTS_MODE") == "relevance":
            from native_fts_relevance import run_relevance

            run_relevance(conn,root,work)
            return
        if os.environ.get("NATIVE_FTS_MODE") == "shared":
            run_shared_chain(conn,root,work)
            return
        item = prepare_accepted(root,work,source)
        stage = work / "stage"
        manifest = stage_manifest(stage,item)
        if os.environ.get("NATIVE_FTS_MODE") == "math-real":
            from native_fts_formal import run_real_formal

            run_real_formal(conn,item,work)
            return
        if os.environ.get("NATIVE_FTS_MODE") == "reader":
            run_reader_chain(conn,item,work)
            return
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
