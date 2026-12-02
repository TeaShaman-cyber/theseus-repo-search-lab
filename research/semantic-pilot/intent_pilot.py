"""Fresh-query intent and abstention evaluation on the verified 003 pool."""
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

from graph_pilot import capture, representation, batch_identity, typed_adjacency, expand
from pilot import ROOT, lexical, fuse, score
from ablation import BgeEncoder, rank_metrics


def route(query):
    q=query.casefold().strip()
    if q.startswith("find a dependency of "):
        return "forward"
    if q.startswith("find a theorem using "):
        return "reverse"
    return "rrf"


def anchored(ranking,anchor,adj):
    return [i for i in ranking if i in adj.get(anchor,set())]


def gates(cosine,threshold,lexical_rank):
    c=cosine>threshold
    l=bool(lexical_rank)
    return dict(cosine=c,lexical=l,both=c and l)


def experiment(model,model_dir,cache):
    import numpy as np
    base=json.loads((ROOT/"003-panel.json").read_text())
    panel=json.loads((ROOT/"004-panel.json").read_text())
    calibration=json.loads((ROOT/f"003-{model}-receipt.json").read_text())
    if hashlib.sha256((ROOT/"003-panel.json").read_bytes()).hexdigest()!=panel["base_panel_sha256"] or calibration["panel_sha256"]!=panel["base_panel_sha256"]:
        raise ValueError("base panel identity mismatch")
    rows,base_gold,edges,witnesses=capture(base)
    if witnesses!=calibration["witnesses"]:
        raise ValueError("source roster mismatch")
    identity=batch_identity(model,representation(rows),base)
    parts=[]
    for part in range(3):
        with np.load(cache/(model+"-"+str(part)+".npz"),allow_pickle=False) as f:
            lo=len(rows)*part//3
            hi=len(rows)*(part+1)//3
            if str(f["identity"])!=identity or int(f["lo"])!=lo or int(f["hi"])!=hi or f["vectors"].shape!=(hi-lo,384):
                raise ValueError("vector part mismatch")
            parts.append(f["vectors"])
    vectors=np.concatenate(parts)
    if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-5):
        raise ValueError("vector norms")
    forward,reverse=typed_adjacency(edges)
    threshold=max(r["top1_cosine"] for r in calibration["results"] if r["cohort"]=="absent")
    db=sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(path,hint,text,tokenize='unicode61')")
    db.executemany("INSERT INTO docs VALUES(?,?,?)",[(r["path"],r["hint"],r["text"]) for r in rows])
    def resolve(source,hint):
        found=[i for i,r in enumerate(rows) if r["source"]==source and r["hint"]==hint]
        if len(found)!=1:
            raise ValueError("ambiguous witness "+str((source,hint,found)))
        return found[0]
    def ref(i):
        return {k:rows[i][k] for k in ("source","id","hint","sha256")}
    tasks=[]
    for tid,cohort,query,reform,source,hint,anchor in panel["tasks"]:
        gold=resolve(source,hint) if hint else None
        a=resolve(source,anchor) if anchor else None
        direction=route(query)
        adj={"forward":forward,"reverse":reverse}.get(direction)
        if a is not None and (adj is None or gold not in adj.get(a,set())):
            raise ValueError("gold not directly connected: "+tid)
        tasks.append((tid,cohort,query,reform,gold,a,direction,adj))
    if model=="user2":
        from local_user2 import User2Encoder
        encoder=User2Encoder(model_dir)
    else:
        encoder=BgeEncoder(model_dir)
    results=[]
    for tid,cohort,query,reform,gold,a,direction,adj in tasks:
        original=lexical(db,query,"OR")
        rewritten=lexical(db,reform,"OR")
        q=np.asarray(encoder.encode([query],query=True)[0],dtype=np.float32)
        if q.shape!=(384,) or not np.isfinite(q).all() or not np.isclose(np.linalg.norm(q),1,atol=1e-5):
            raise ValueError("query vector")
        sims=vectors@q
        full=sorted(range(len(rows)),key=lambda i:(-float(sims[i]),i))
        dense=full[:20]
        base_rank=fuse(original,dense)
        always=expand(base_rank,reverse)
        routed=base_rank if adj is None else expand(base_rank,adj)
        rankings=dict(lexical=original,reformulated=rewritten,dense=dense,rrf=base_rank,always_reverse=always,routed=routed)
        if a is not None:
            rankings["anchored"]=anchored(full,a,adj)
        cosine=float(sims[full[0]])
        result=dict(task=tid,cohort=cohort,direction=direction,top1_cosine=cosine,
                    gates=gates(cosine,threshold,original),gold=ref(gold) if gold is not None else None,
                    rankings={name:dict(rank=score(rank,gold) if gold is not None else None,top10=[ref(i) for i in rank[:10]]) for name,rank in rankings.items()})
        if a is not None:
            result["anchor"]=ref(a)
            result["degree"]=len(adj.get(a,set()))
            result["witnesses"]=[{"relation":rel,"grade":grade} for x,y,rel,grade in edges
                if (x,y)==((a,gold) if direction=="forward" else (gold,a))]
        results.append(result)
    totals={}
    for cohort in ("statement","dependency","dependent","positive","absent","unjudged"):
        selected=[r for r in results if r["cohort"]==cohort or cohort=="positive" and r["gold"] is not None]
        totals[cohort]={"n":len(selected),"accepted":{g:sum(r["gates"][g] for r in selected) for g in ("cosine","lexical","both")}}
        if cohort not in ("absent","unjudged"):
            totals[cohort]["rankings"]={m:rank_metrics([r["rankings"][m]["rank"] for r in selected]) for m in selected[0]["rankings"] if all(m in r["rankings"] for r in selected)}
            totals[cohort]["gated_routed"]={g:rank_metrics([r["rankings"]["routed"]["rank"] if r["gates"][g] else None for r in selected]) for g in ("cosine","lexical","both")}
    if capture(base)!=(rows,base_gold,edges,witnesses):
        raise ValueError("source changed")
    return dict(status="PASS",model=model,panel_sha256=hashlib.sha256((ROOT/"004-panel.json").read_bytes()).hexdigest(),
                threshold=threshold,calibration="max of 003 two absent controls, strict greater",
                source_unchanged=True,totals=totals,results=results)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",choices=["bge","user2"],required=True)
    p.add_argument("--model-dir",type=Path,required=True)
    p.add_argument("--cache",type=Path,required=True)
    p.add_argument("--receipt",type=Path,required=True)
    a=p.parse_args()
    result=experiment(a.model,a.model_dir,a.cache)
    a.receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k!="results"},ensure_ascii=False))


if __name__=="__main__":
    main()
