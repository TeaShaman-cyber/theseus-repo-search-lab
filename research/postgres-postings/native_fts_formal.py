"""Measure explicit literal/phrase verification on the existing native index.

Fixture only: no serving contract change, no additional index, no post-Top-K filter.
"""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing

from native_fts_pilot import fts_query

# Freeze controls before executing on the accepted corpus.
LITERALS = ("a ≥ b", "a ≤ b", "a = b", "a ≠ b", "∀ x, P x", "∃ x, P x",
            "P → Q", "P ↔ Q", "x + y", "x - y", "zzzz_no_hit_401")
PHRASES = ("Nat Prime", "monotone Boolean function", "Poincare manifold",
           "Fermat prime", "insertion sort", "partial order", "linear order",
           "least fixed point", "monotone function")
DOC = "public.to_ftsdoc('simple',translate(coalesce(declaration_hint,'') || ' ' || text,'./','  '))"
HINT = "public.to_ftsdoc('simple',translate(coalesce(declaration_hint,''),'./','  '))"
BODY = "public.to_ftsdoc('simple',translate(text,'./','  '))"
CANDIDATE = DOC + " OPERATOR(public.@@@) public.to_ftsquery('simple',%s)"
LITERAL = "(coalesce(declaration_hint,'') ~ %s OR text ~ %s)"
LITERAL_FAST = """(
    CASE WHEN strpos(coalesce(declaration_hint,''),%s)>0
         THEN coalesce(declaration_hint,'') ~ %s ELSE false END
    OR CASE WHEN strpos(text,%s)>0 THEN text ~ %s ELSE false END
)"""
PHRASE = ("(public.fts_match(" + HINT + ",public.to_ftsquery('simple',%s)) OR "
          "public.fts_match(" + BODY + ",public.to_ftsquery('simple',%s)))")
STATS = """WITH st AS MATERIALIZED (
    SELECT ndocs,avgdl,public.fts_index_df(%s::regclass,public.to_ftsquery('simple',%s)) AS dfs
    FROM public.fts_index_stats(%s::regclass)
) """
SCORE = "public.fts_bm25(" + DOC + ",public.to_ftsquery('simple',%s),st.ndocs,st.avgdl,st.dfs)"


def formal_query(expression: str) -> tuple[str, str]:
    terms = re.findall(r"\w+", expression)
    if not terms:
        raise ValueError("formal fixture requires a lexical anchor")
    # PostgreSQL ARE literal escaping; never accept an arbitrary regular expression.
    escaped = re.sub(r"([\\.^$*+?{}\[\]()|])", r"\\\1", expression)
    return (fts_query(terms, "AND"),
            r"(?<![[:alnum:]_'′])"+escaped+r"(?![[:alnum:]_'′])")


def literal_filter_args(expression: str, pattern: str) -> tuple[str, str, str, str]:
    return expression, pattern, expression, pattern


def source_witnesses(path):
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        rows = db.execute("SELECT id,declaration_hint,text,content_sha256 FROM sources ORDER BY id").fetchall()
    if any(hashlib.sha256(body.encode()).hexdigest()!=sha for _,_,body,sha in rows):
        raise ValueError("source text digest mismatch")
    return rows


def literal_reference(rows, expression):
    pattern = re.compile(r"(?<![\w'′])"+re.escape(expression)+r"(?![\w'′])")
    return {rid for rid,hint,body,_ in rows if pattern.search(hint or "") or pattern.search(body)}


def run_case(conn, index, sources, expression, mode, phrase_reference=None):
    if mode == "literal":
        query, value = formal_query(expression)
        predicate = LITERAL
        reference = literal_reference(sources,expression)
    else:
        query = fts_query([expression],"AND")
        value = query
        predicate = PHRASE
        if phrase_reference is None:
            raise ValueError("missing offline phrase reference")
        reference = phrase_reference
    params = (query,value,value)
    matched = {r[0] for r in conn.execute(
        "SELECT id FROM sources WHERE "+CANDIDATE+" AND "+predicate,params)}
    statement = (STATS+"SELECT id,"+SCORE+" AS score FROM sources CROSS JOIN st WHERE "
                 +CANDIDATE+" AND "+predicate+" ORDER BY score DESC,source_path COLLATE \"C\",source_start_line,doc LIMIT %s")
    args = (index,query,index,query,*params,5)
    fast_statement = statement.replace(LITERAL,LITERAL_FAST) if mode=="literal" else None
    fast_args = (index,query,index,query,query,*literal_filter_args(expression,value),5)
    if fast_statement is not None:
        fast_matched = {r[0] for r in conn.execute(
            "SELECT id FROM sources WHERE "+CANDIDATE+" AND "+LITERAL_FAST,
            (query,*literal_filter_args(expression,value)))}
        if fast_matched != reference:
            raise ValueError("literal prefilter changed membership")
    normal = """SELECT s.id FROM public.fts_search(%s::regclass,public.to_ftsquery('simple',%s),%s) f
        JOIN sources s ON s.ctid=f.ctid ORDER BY f.score DESC,s.source_path COLLATE "C",s.source_start_line,s.doc"""
    top50 = [r[0] for r in conn.execute(normal,(index,query,50))]
    timings: dict[str,list[float]] = {"native":[],"verified":[]}
    outcomes: dict[str,list[list[str]]] = {"native":[],"verified":[]}
    if fast_statement is not None:
        timings["prefilter"] = []
        outcomes["prefilter"] = []
    order = ("native","verified","prefilter","prefilter","verified","native") if fast_statement else ("native","verified","verified","native")
    for arm in order:
        t = time.monotonic_ns()
        if arm=="native":
            result = conn.execute(normal,(index,query,5)).fetchall()
        elif arm=="prefilter" and fast_statement is not None:
            result = conn.execute(fast_statement,fast_args).fetchall()
        else:
            result = conn.execute(statement,args).fetchall()
        timings[arm].append((time.monotonic_ns()-t)/1e6)
        outcomes[arm].append([r[0] for r in result])
    plan = conn.execute("EXPLAIN (ANALYZE,BUFFERS,TIMING OFF,FORMAT JSON) "+statement,args).fetchone()[0][0]
    fast_plan = (conn.execute("EXPLAIN (ANALYZE,BUFFERS,TIMING OFF,FORMAT JSON) "+fast_statement,
                              fast_args).fetchone()[0][0] if fast_statement else None)
    if fast_statement and outcomes["prefilter"] != outcomes["verified"]:
        raise ValueError("literal prefilter changed ranked results")
    verified = outcomes["verified"][0]
    receipt = {"kind":"formal_case","mode":mode,"expression":expression,
               "reference_count":len(reference),"match_count":len(matched),
               "missing":sorted(reference-matched),"extra":sorted(matched-reference),
               "native_top50_valid":len(reference.intersection(top50)),
               "native_top5":outcomes["native"],"verified_top5":outcomes["verified"],
               "ms":timings,"plan":plan,"prefilter_plan":fast_plan}
    print(json.dumps(receipt,ensure_ascii=False),flush=True)
    if (matched!=reference or len(verified)!=min(5,len(reference))
            or len(set(verified))!=len(verified) or not set(verified)<=reference
            or outcomes["verified"][0]!=outcomes["verified"][1]):
        raise ValueError("formal fixture completeness or repeat witness differs")


def run_real_formal(conn,item,work):
    from materialize import grant_verified_reader
    from native_fts_pilot import prepare_reader_fixture
    from pg_reader.reader import open_generation

    schema,identity = prepare_reader_fixture(conn,item,work)
    sources = source_witnesses(work/"split/search.sqlite")
    print(json.dumps({"kind":"formal_inventory","source":item.source_id,"rows":len(sources),
                      "source_roster_sha256":hashlib.sha256(json.dumps(
                          [(r[0],r[3]) for r in sources],ensure_ascii=False).encode()).hexdigest(),
                      "generation":identity,"layout":"split-dot-slash-v2; no added index"}),flush=True)
    conn.execute("CREATE ROLE repo_search_reader NOLOGIN")
    grant_verified_reader(conn,schema)
    conn.execute("GRANT EXECUTE ON FUNCTION public.fts_search(regclass,public.ftsquery,integer) TO repo_search_reader")
    conn.execute("SET ROLE repo_search_reader")
    try:
        for mode,expressions in (("literal",LITERALS),("phrase",PHRASES)):
            for expression in expressions:
                reference = None
                if mode=="phrase":
                    # Offline exhaustive oracle only; measured reads below retain 15s.
                    # Neither the production reader nor its deadline is modified.
                    print(json.dumps({"kind":"offline_reference_start","expression":expression}),flush=True)
                    with open_generation(conn,item,identity,indexed_suffix=True):
                        conn.execute("SET LOCAL statement_timeout = '120s'")
                        value = fts_query([expression],"AND")
                        reference = {r[0] for r in conn.execute(
                            "SELECT id FROM sources WHERE "+PHRASE,(value,value))}
                    print(json.dumps({"kind":"offline_reference_complete","expression":expression,
                                      "count":len(reference)}),flush=True)
                print(json.dumps({"kind":"measured_case_start","mode":mode,"expression":expression}),flush=True)
                with open_generation(conn,item,identity,indexed_suffix=True):
                    run_case(conn,schema+".fts_docs_idx",sources,expression,mode,reference)
    finally:
        conn.execute("RESET ROLE")
