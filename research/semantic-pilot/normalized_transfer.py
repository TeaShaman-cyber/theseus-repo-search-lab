"""016: post-hoc full-projection identifier-normalization and pooling diagnostic."""
import hashlib
import json
import re
import resource
import sqlite3
import time
from collections import defaultdict
from contextlib import ExitStack, closing
from pathlib import Path

from rewrite_pilot import cleanup, rewrite, identifier_words
from transfer_015 import ROOT, ALL_SOURCES, rank_of
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection

BASE_SHA = "472faea32761d98062d46f13f883a08003389f52a390c70338b00de6e1ed2fe7"
REWRITE_SHA = "80a68ab6c82c00e13cecda2d0fbe5d3aa425255dbdcb36e32e1a12527cb64fad"
BUDGET = 50
LIMIT = 30


def build_index(rows, normalized):
    db = sqlite3.connect(":memory:")
    try:
        cols = "hint,text,aliases" if normalized else "hint,text"
        db.execute(f"CREATE VIRTUAL TABLE docs USING fts5({cols},tokenize='unicode61')")
        if normalized:
            db.executemany("INSERT INTO docs(rowid,hint,text,aliases) VALUES(?,?,?,?)",
                [(i,h,t,identifier_words(h or "")) for i,h,t in rows])
        else:
            db.executemany("INSERT INTO docs(rowid,hint,text) VALUES(?,?,?)", rows)
        db.commit()
    except Exception:
        db.close()
        raise
    return closing(db)


def terms(query):
    return tuple(dict.fromkeys(t.casefold() for t in re.findall(r"\w+",query)))


def query_expression(query):
    return " OR ".join(f'"{t}"' for t in terms(query))


def rank(db, query, limit):
    expr = query_expression(query)
    return [int(row[0]) for row in db.execute(
        "SELECT rowid FROM docs WHERE docs MATCH ? ORDER BY bm25(docs),rowid LIMIT ?",
        (expr,limit))] if expr else []


def coverage(db, roster, query):
    counts = dict.fromkeys(roster,0)
    for term in terms(query):
        for rowid, in db.execute("SELECT rowid FROM docs WHERE docs MATCH ?",(f'"{term}"',)):
            if rowid in counts:
                counts[rowid] += 1
    return sorted(roster,key=lambda i:-counts[i])


def index_bytes(db):
    return db.execute("PRAGMA page_count").fetchone()[0]*db.execute("PRAGMA page_size").fetchone()[0]


def run():
    raw=(ROOT/"015-transfer-receipt.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest()==BASE_SHA
    assert hashlib.sha256((ROOT/"rewrite_pilot.py").read_bytes()).hexdigest()==REWRITE_SHA
    original=json.loads(raw)
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest=accepted_catalog_sha256(catalog)
    assert digest==original["catalog"]
    tasks=[r for r in original["results"] if r["budget"]==BUDGET]
    assert len(tasks)==26
    rows=[]; by_source=defaultdict(list); identities={}; lookup={}
    dbs={}; witnesses=original["witnesses"]
    start=time.monotonic()
    with ExitStack() as stack:
        for w in witnesses:
            src=w["source"]
            item=next(i for i in catalog.corpora if i.source_id==src)
            root=Path.home()/".cache/theseus-repo-search/split-v1"/w["artifact"]/w["fingerprint"]
            rec=verify_split_projection(root,root.name)
            assert rec["artifact_identity"]==item.artifact_identity and split_projection_sha256(rec)==item.split_projection_sha256==w["projection"]
            db=stack.enter_context(closing(sqlite3.connect((root/"search.sqlite").as_uri()+"?mode=ro",uri=True)))
            dbs[src]=db
            for rid,hint,t,sha in db.execute("SELECT id,declaration_hint,text,content_sha256 FROM sources ORDER BY source_path,source_start_line,id"):
                assert hashlib.sha256(t.encode()).hexdigest()==sha
                i=len(rows)+1
                row=(i,hint or "",t)
                rows.append(row);by_source[src].append(row)
                identities[i]=(src,rid,sha)
                assert (src,rid) not in lookup
                lookup[(src,rid)]=i
        assert set(dbs)==set(ALL_SOURCES)
        # Compare on the identical complete source-row universe, including unbound fragments.
        pooled_raw=stack.enter_context(build_index(rows,False))
        pooled_norm=stack.enter_context(build_index(rows,True))
        shards={s:stack.enter_context(build_index(part,True)) for s,part in by_source.items()}
        footprint={"raw_pooled":index_bytes(pooled_raw),"normalized_pooled":index_bytes(pooled_norm),
                   "normalized_shards":sum(index_bytes(db) for db in shards.values())}
        setup=time.monotonic()-start
        start=time.monotonic()
        results=[]
        for task in tasks:
            gold=tuple(task["gold"]) if task["gold"] else None
            gold_row=None
            if gold:
                exact=search_connection(dbs[gold[0]],gold[1],limit=1,mode="evidence")
                assert len(exact)==1 and exact[0].declaration_id==gold[1]
                gold_row=lookup[(gold[0],exact[0].source_row_id)]
                assert hashlib.sha256(exact[0].text.encode()).hexdigest()==identities[gold_row][2]
            for qmode,query in (("raw",task["query"]),("clean",cleanup(task["query"])),("expanded",rewrite(task["query"]))):
                local={s:rank(db,query,BUDGET) for s,db in shards.items()}
                local_order=[i for _,_,i in sorted((j,s,i) for s,rr in local.items() for j,i in enumerate(rr,1))]
                norm_coverage=coverage(pooled_norm,local_order,query)
                assert len(norm_coverage)==len(set(norm_coverage)) and set(norm_coverage)==set(local_order)
                arms={"raw_pooled":rank(pooled_raw,query,BUDGET*len(shards)),
                      "normalized_pooled":rank(pooled_norm,query,BUDGET*len(shards)),
                      "normalized_coverage":norm_coverage}
                results.append(dict(task=task["task"],qmode=qmode,query=query,gold=list(gold) if gold else None,
                    gold_row=identities[gold_row] if gold else None,
                    scoped_candidate_rank=rank_of(local[gold[0]],gold_row) if gold else None,
                    correct_source_seed=bool(gold and any(identities[i][0]==gold[0] for i in norm_coverage[:5])),
                    arms={a:{"rank":rank_of(v,gold_row),"count":len(v),
                             "roster":[identities[i] for i in v]} for a,v in arms.items()}))
        elapsed=time.monotonic()-start
        for w in witnesses:
            root=Path.home()/".cache/theseus-repo-search/split-v1"/w["artifact"]/w["fingerprint"]
            assert split_projection_sha256(verify_split_projection(root,root.name))==w["projection"]
    summary={}
    for mode in ("raw","clean","expanded"):
        known=[r for r in results if r["gold"] and r["qmode"]==mode]
        assert len(known)==24
        summary[mode]={"correct_source_top5":sum(r["correct_source_seed"] for r in known),
                       "scoped":sum(r["scoped_candidate_rank"] is not None for r in known),
                       "arms":{}}
        for a in known[0]["arms"]:
            summary[mode]["arms"][a]={"hits":{str(k):sum(r["arms"][a]["rank"] is not None and r["arms"][a]["rank"]<=k for r in known)
                                              for k in (10,30,50,100)},
                "all":sum(r["arms"][a]["rank"] is not None for r in known),
                "slots":sum(r["arms"][a]["count"] for r in known),
                "absent_with_candidates":sum(r["arms"][a]["count"]>0 for r in results if not r["gold"] and r["qmode"]==mode)}
    return dict(status="PASS",kind="post-hoc source-row retrieval diagnostic",catalog=digest,base_sha256=BASE_SHA,
                rewrite_sha256=REWRITE_SHA,rows=len(rows),source_counts={s:len(v) for s,v in by_source.items()},
                setup_seconds=setup,evaluation_seconds=elapsed,peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                footprint_bytes=footprint,summary=summary,witnesses=witnesses,results=results)


if __name__=="__main__":
    import sys
    d=run()
    Path(sys.argv[1]).write_text(json.dumps(d,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in d.items() if k not in ("results","witnesses")},ensure_ascii=False))
