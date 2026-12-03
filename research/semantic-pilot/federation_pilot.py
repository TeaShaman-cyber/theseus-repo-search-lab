"""Research-only federated candidate ordering versus pooled FTS5 (#303/008)."""
import argparse
import hashlib
import json
import math
import re
import sqlite3
import time
from pathlib import Path

from graph_pilot import capture
from pilot import ROOT, score
from rewrite_pilot import rewrite
from ablation import rank_metrics

PINS={
    "003-panel.json":"a98a127a86ff78aea586da5c5a8015ea69f46a89d76cad91767a3076382a3bf2",
    "006-panel.json":"d4f8c0968593ac063e20f8f8dcaa498196c22617d982ecbb251103c75f45a092",
    "rewrite_pilot.py":"80a68ab6c82c00e13cecda2d0fbe5d3aa425255dbdcb36e32e1a12527cb64fad",
}
ARMS=("baseline","coverage","idf_coverage","pooled_restricted","pooled_oracle")


def make_index(rows, indices):
    db=sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(hint,text,tokenize='unicode61')")
    db.executemany("INSERT INTO docs(rowid,hint,text) VALUES(?,?,?)",
                   [(i+1,rows[i]["hint"],rows[i]["text"]) for i in indices])
    return db


def query_terms(query):
    return re.findall(r"\w+",query)


def matches(db, expression, limit):
    if not expression:
        return []
    return [int(i)-1 for i, in db.execute(
        "SELECT rowid FROM docs WHERE docs MATCH ? ORDER BY bm25(docs),rowid LIMIT ?",
        (expression,limit))]


class Pool:
    def __init__(self,rows):
        self.rows=rows
        self.global_index=make_index(rows,range(len(rows)))
        self.shards={s:make_index(rows,[i for i,r in enumerate(rows) if r["source"]==s])
                     for s in sorted({r["source"] for r in rows})}

    def close(self):
        for db in [self.global_index,*self.shards.values()]:
            db.close()

    def rank(self,query,budget):
        tokens=query_terms(query)
        expr=" OR ".join('"'+t+'"' for t in tokens)
        local=[(rank,s,i) for s,db in self.shards.items()
               for rank,i in enumerate(matches(db,expr,budget),1)]
        base=[i for _,_,i in sorted(local)]
        # Shared document frequencies are computed on the same frozen union.
        # This is not a comparison of raw scores from different shards.
        count={i:0 for i in base}
        weighted={i:0.0 for i in base}
        for term in dict.fromkeys(t.casefold() for t in tokens):
            docs=set(matches(self.global_index,'"'+term+'"',len(self.rows)))
            weight=math.log((len(self.rows)+1)/(len(docs)+1))
            for i in docs.intersection(count):
                count[i]+=1
                weighted[i]+=weight
        order={i:j for j,i in enumerate(base)}
        pooled=matches(self.global_index,expr,len(self.rows))
        return dict(baseline=base,
                    coverage=sorted(base,key=lambda i:(-count[i],order[i])),
                    idf_coverage=sorted(base,key=lambda i:(-weighted[i],-count[i],order[i])),
                    pooled_restricted=[i for i in pooled if i in order],
                    pooled_oracle=pooled)


def experiment():
    for name,pin in PINS.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=pin:
            raise ValueError("input drift "+name)
    panels=[json.loads((ROOT/n).read_text()) for n in ("003-panel.json","006-panel.json")]
    snapshots=[capture(p) for p in panels]
    rows=[]; tasks=[]
    for panel,(part,gold,_,_) in zip(panels,snapshots):
        offset=len(rows)
        rows.extend(part)
        for tid,cohort,q,_,_ in panel["tasks"]:
            tasks.append((panel["schema"].rsplit(".",1)[-1]+":"+tid,cohort,q,
                          offset+gold[tid] if tid in gold else None))
    if len(rows)!=974 or len({r["source"] for r in rows})!=6:
        raise ValueError("pool drift")
    pool=Pool(rows)
    def ref(i):
        return {k:rows[i][k] for k in ("source","id","sha256")}
    result=[]
    started=time.monotonic()
    try:
        for tid,cohort,q,g in tasks:
            for mode,query in (("raw",q),("expanded",rewrite(q))):
                for budget in (5,20):
                    ranks=pool.rank(query,budget)
                    if any(set(ranks[a])!=set(ranks["baseline"]) for a in ARMS[1:4]):
                        raise ValueError("candidate membership mismatch")
                    result.append(dict(task=tid,cohort=cohort,mode=mode,budget=budget,
                        query=query,gold=ref(g) if g is not None else None,
                        candidate_count=len(ranks["baseline"]),
                        candidate_contains_gold=g in ranks["baseline"],
                        rankings={a:dict(rank=score(r,g) if g is not None else None,
                            top10=[ref(i) for i in r[:10]]) for a,r in ranks.items()}))
    finally:
        pool.close()
    wall=time.monotonic()-started
    if snapshots!=[capture(p) for p in panels]:
        raise ValueError("source changed")
    totals={}
    for mode in ("raw","expanded"):
        for budget in (5,20):
            for cohort in ("en","structural","absent"):
                group=[r for r in result if (r["mode"],r["budget"],r["cohort"])==(mode,budget,cohort)]
                totals[f"{mode}/{budget}/{cohort}"]=dict(n=len(group),
                    candidate_contains_gold=sum(r["candidate_contains_gold"] for r in group),
                    arms={a:dict(rank_metrics([r["rankings"][a]["rank"] for r in group]) if cohort!="absent" else {},
                        queries_with_candidates=sum(bool(r["rankings"][a]["top10"]) for r in group)) for a in ARMS})
    return dict(status="PASS",pins=PINS,algorithm_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        rows=len(rows),witnesses=[w for s in snapshots for w in s[3]],source_unchanged=True,
        evaluation_seconds=round(wall,4),totals=totals,results=result)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--receipt",type=Path,required=True)
    a=p.parse_args()
    result=experiment()
    a.receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k not in ("results","witnesses")},ensure_ascii=False))
