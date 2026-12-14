"""Research-only replay of frozen public Lean panels and phrase-boundary controls."""
import hashlib
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path


def fuse_top10(left, right):
    totals: dict[int, float] = defaultdict(float)
    for ranking in (left[:10], right[:10]):
        if len(set(ranking)) != len(ranking):
            raise ValueError("duplicate candidate")
        for rank, doc in enumerate(ranking, 1):
            totals[doc] += 1 / (60 + rank)
    return sorted(totals, key=lambda doc: (-totals[doc], doc))[:10]


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_sources(root, work, panels):
    from theseus_repo_search.accepted_catalog import load_accepted_catalog
    from theseus_repo_search.multicorpus import ensure_local_corpus
    from theseus_repo_search.split_projection import (
        build_split_projection,
        split_projection_sha256,
    )

    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    items = {item.source_id: item for item in catalog.corpora}
    paths: dict[str, Path] = {}
    for panel in panels:
        for witness in panel["witnesses"]:
            source = witness["source"]
            item = items[source]
            if (item.artifact_identity, item.split_projection_sha256) != (witness["artifact"], witness["projection"]):
                raise ValueError("historical accepted pin changed: " + source)
            if source not in paths:
                state = ensure_local_corpus(catalog, source, repository_root=root, cache_root=work / "cache")
                target = work / source / "split"
                receipt = build_split_projection(state.db_path, target, state.projection_fingerprint)
                if (receipt["artifact_identity"] != item.artifact_identity
                        or split_projection_sha256(receipt) != item.split_projection_sha256
                        or state.projection_fingerprint != witness["fingerprint"]):
                    raise ValueError("rebuilt source pin mismatch")
                paths[source] = target / "search.sqlite"
    return paths


def capture_rows(panel, paths):
    from theseus_repo_search.retrieval import search_connection

    rows: list[dict[str, str]] = []
    gold: dict[str, int] = {}
    for source, scope in panel["scope"].items():
        start = len(rows)
        with closing(sqlite3.connect(paths[source].as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
            for path in scope:
                for rid, hint, body, sha in db.execute(
                    "SELECT id,declaration_hint,text,content_sha256 FROM sources WHERE source_path=? ORDER BY id",
                    (path,)
                ):
                    if digest(body) != sha:
                        raise ValueError("source text digest mismatch")
                    rows.append({"source": source, "id": rid, "sha256": sha,
                                 "path": path, "hint": hint or "", "body": body})
            witness = next(w for w in panel["witnesses"] if w["source"] == source)
            if len(rows)-start != witness["rows"]:
                raise ValueError("module roster differs")
            lookup = {r["id"]: i for i, r in enumerate(rows[start:], start+1)}
            for task in panel["tasks"]:
                if task["source"] != source or task["gold"] is None:
                    continue
                hits = search_connection(db, task["declaration"], mode="evidence", limit=1)
                if (len(hits) != 1 or hits[0].declaration_id != task["declaration"]
                        or hits[0].source_row_id is None):
                    raise ValueError("gold declaration witness differs")
                doc = lookup[hits[0].source_row_id]
                r = rows[doc-1]
                if (any(r[k] != task["gold"][k] for k in ("source", "id", "sha256"))
                        or hits[0].text != r["body"]):
                    raise ValueError("gold text differs")
                gold[task["id"]] = doc
    if len(rows) != panel["rows"] or len(gold) != sum(t["gold"] is not None for t in panel["tasks"]):
        raise ValueError("frozen panel roster differs")
    keys = {(r["source"], r["id"], r["sha256"]): i for i, r in enumerate(rows, 1)}
    if len(keys) != len(rows):
        raise ValueError("duplicate source identity")
    dense = {t["id"]: [keys[(r["source"], r["id"], r["sha256"])] for r in t["dense_top10"]]
             for t in panel["tasks"]}
    return rows, gold, dense


def pg_rank(conn, index, table, query, count):
    from native_fts_pilot import index_scores_valid
    from psycopg import sql

    statement = sql.SQL(
        "SELECT d.doc,f.score FROM fts_search(%s::regclass,to_ftsquery('simple',%s),%s) f "
        "JOIN {} d ON d.ctid=f.ctid ORDER BY f.score DESC,d.doc"
    ).format(sql.Identifier(table))
    rows = conn.execute(statement, (index, query, count)).fetchall()
    if not index_scores_valid(rows) or len(rows) > count:
        raise ValueError("invalid native ranked rows")
    return [r[0] for r in rows]


def phrase_panel(conn):
    from native_fts_pilot import fts_query

    conn.execute("CREATE TABLE phrase_docs(doc integer PRIMARY KEY,hint text,body text)")
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO phrase_docs VALUES (%s,%s,%s)", [
            (1, "alpha", "beta"), (2, "alpha beta", ""), (3, "", "alpha beta"),
            (4, "alpha", "gamma beta"), (5, "", "beta alpha"),
            (6, "", "Nat.Prime"), (7, "", "Nat unrelated Prime"),
            (8, "", "1/Theorem"), (9, "", "insertion_sort"),
            (10, "", "insertion sort"), (11, "", "α ℕ"), (12, "", "alpha alpha beta"),
        ])
    conn.execute("""CREATE INDEX phrase_v2 ON phrase_docs USING fts
        (to_ftsdoc('simple',translate(hint || ' ' || body,'./','  '))) WITH (positions=on)""")
    # Diagnostic only: a token separating fields prevents cross-field adjacency.
    # It alters length/statistics, so must not silently become production layout.
    conn.execute("""CREATE INDEX phrase_boundary ON phrase_docs USING fts
        (to_ftsdoc('simple',translate(hint || ' zzzfieldboundary303 ' || body,'./','  '))) WITH (positions=on)""")
    conn.execute("VACUUM ANALYZE phrase_docs")
    cases = [(("alpha beta",),"AND"), (("alpha","beta"),"AND"), (("Nat Prime",),"AND"),
             (("theorem",),"AND"), (("insertion_sort",),"AND"), (("insertion sort",),"AND"),
             (("α",),"AND"), (("ℕ",),"AND")]
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE docs USING fts5(hint,body,tokenize='unicode61')")
        db.executemany("INSERT INTO docs(rowid,hint,body) VALUES(?,?,?)",
                       conn.execute("SELECT doc,hint,body FROM phrase_docs ORDER BY doc").fetchall())
        for terms,op in cases:
            query = fts_query(terms,op)
            old = (f" {op} ").join('"'+term+'"' for term in terms)
            sqlite_ids = sorted(r[0] for r in db.execute("SELECT rowid FROM docs WHERE docs MATCH ?",(old,)))
            v2 = sorted(pg_rank(conn,"phrase_v2","phrase_docs",query,12))
            boundary = sorted(pg_rank(conn,"phrase_boundary","phrase_docs",query,12))
            print(json.dumps({"kind":"phrase_control","terms":terms,"op":op,
                              "sqlite":sqlite_ids,"pg_v2":v2,"pg_boundary":boundary},
                             ensure_ascii=False),flush=True)
            if terms == ("alpha beta",) and (sqlite_ids != [2,3,12] or boundary != sqlite_ids):
                raise ValueError("field-boundary phrase control failed")
            if terms == ("alpha","beta") and boundary != sqlite_ids:
                raise ValueError("field-boundary conjunction control failed")


def compare_panel(conn, panel, paths):
    from native_fts_pilot import fts_query

    rows,gold,dense = capture_rows(panel,paths)
    conn.execute("CREATE TABLE relevance_docs(doc integer PRIMARY KEY,path text,hint text,body text)")
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO relevance_docs VALUES (%s,%s,%s,%s)",
                       [(i,r["path"],r["hint"],r["body"]) for i,r in enumerate(rows,1)])
    conn.execute("""CREATE INDEX relevance_hint ON relevance_docs USING fts
        (to_ftsdoc('simple',translate(hint || ' ' || body,'./','  '))) WITH (positions=on)""")
    conn.execute("""CREATE INDEX relevance_path ON relevance_docs USING fts
        (to_ftsdoc('simple',translate(path || ' ' || hint || ' ' || body,'./','  '))) WITH (positions=on)""")
    conn.execute("VACUUM ANALYZE relevance_docs")
    print(json.dumps({"kind":"relevance_inventory","panel":panel["name"],"rows":len(rows),
                      "gold":len(gold),"witnesses":panel["witnesses"],
                      "row_identity_sha256":digest(json.dumps([(r["source"],r["id"],r["sha256"]) for r in rows],ensure_ascii=False))},
                     ensure_ascii=False),flush=True)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE hints USING fts5(hint,body,tokenize='unicode61')")
        db.execute("CREATE VIRTUAL TABLE paths USING fts5(path,hint,body,tokenize='unicode61')")
        db.executemany("INSERT INTO hints(rowid,hint,body) VALUES(?,?,?)",
                       [(i,r["hint"],r["body"]) for i,r in enumerate(rows,1)])
        db.executemany("INSERT INTO paths(rowid,path,hint,body) VALUES(?,?,?,?)",
                       [(i,r["path"],r["hint"],r["body"]) for i,r in enumerate(rows,1)])
        for task in panel["tasks"]:
            terms = re.findall(r"\w+",task["query"])
            if not terms:
                raise ValueError("empty frozen query")
            expression = " OR ".join('"'+term+'"' for term in terms)
            pg_query = fts_query(terms,"OR")
            rankings = {
                "sqlite_hint":[r[0] for r in db.execute(
                    "SELECT rowid FROM hints WHERE hints MATCH ? ORDER BY bm25(hints),rowid LIMIT 10",(expression,))],
                "sqlite_path":[r[0] for r in db.execute(
                    "SELECT rowid FROM paths WHERE paths MATCH ? ORDER BY bm25(paths),rowid LIMIT 10",(expression,))],
                "pg_hint":pg_rank(conn,"relevance_hint","relevance_docs",pg_query,10),
                "pg_path":pg_rank(conn,"relevance_path","relevance_docs",pg_query,10),
                "user2_prefix_replay":dense[task["id"]],
            }
            for arm in ("sqlite_hint","sqlite_path","pg_hint","pg_path"):
                rankings[arm+"_rrf"] = fuse_top10(rankings[arm],dense[task["id"]])
            target = gold.get(task["id"])
            ranks = {k: v.index(target)+1 if target in v else None for k,v in rankings.items()}
            print(json.dumps({"kind":"relevance_query","panel":panel["name"],"task":task["id"],
                              "cohort":task["cohort"],"query":task["query"],"gold":task["gold"],"ranks":ranks,
                              "top10":{k:[{field:rows[i-1][field] for field in ("source","id","sha256")}
                                          for i in v] for k,v in rankings.items()}},ensure_ascii=False),flush=True)
    conn.execute("DROP TABLE relevance_docs")


def run_relevance(conn, root, work):
    panel_file = Path(__file__).with_name("native_fts_relevance_panel.json")
    panel = json.loads(panel_file.read_text())
    print(json.dumps({"kind":"relevance_protocol","panel_sha256":hashlib.sha256(panel_file.read_bytes()).hexdigest(),
                      "historical_revision":panel["revision"],"model":panel["model"],
                      "representation":panel["representation"],"fusion":"matched top10, RRF k60",
                      "scope":"closed historical module pools, no fresh inference"},ensure_ascii=False),flush=True)
    phrase_panel(conn)
    paths = load_sources(root,work,panel["panels"])
    for item in panel["panels"]:
        compare_panel(conn,item,paths)
