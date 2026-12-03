"""Frozen 005 retrieval recipe on disjoint accepted corpora (006)."""
import argparse
import hashlib
import json
import time
from pathlib import Path

from graph_pilot import capture, representation, batch_identity, typed_adjacency
from rewrite_pilot import cleanup, rewrite, index
from pilot import ROOT, lexical, fuse, score
from ablation import BgeEncoder, rank_metrics
from intent_pilot import anchored

PARTS=4


def prepare():
    panel=json.loads((ROOT/"006-panel.json").read_text())
    if hashlib.sha256((ROOT/"rewrite_pilot.py").read_bytes()).hexdigest()!=panel["rewrite_sha256"]:
        raise ValueError("frozen algorithm changed")
    rows,gold,edges,witnesses=capture(panel)
    forward,reverse=typed_adjacency(edges)
    anchors={}
    for task,hint,direction in panel["anchors"]:
        found=[i for i,r in enumerate(rows) if r["source"]==rows[gold[task]]["source"] and r["hint"]==hint]
        if len(found)!=1:
            raise ValueError("ambiguous anchor")
        a=found[0]
        adj={"forward":forward,"reverse":reverse}[direction]
        if gold[task] not in adj.get(a,set()):
            raise ValueError("missing typed anchor witness")
        anchors[task]=(a,direction,adj)
    return panel,rows,gold,edges,witnesses,anchors


def encode_part(model_dir,cache,part):
    import numpy as np
    panel,rows,_,_,_,_=prepare()
    texts=representation(rows)
    identity=batch_identity("bge",texts,panel)
    lo=len(rows)*part//PARTS
    hi=len(rows)*(part+1)//PARTS
    encoder=BgeEncoder(model_dir)
    t=time.monotonic()
    vectors=np.asarray([v for i in range(lo,hi,8) for v in encoder.encode(texts[i:min(hi,i+8)],query=False)],dtype=np.float32)
    qs=np.asarray([encoder.encode([task[2]],query=True)[0] for task in panel["tasks"]],dtype=np.float32) if part==0 else np.empty((0,384),dtype=np.float32)
    if vectors.shape!=(hi-lo,384) or not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-5):
        raise ValueError("invalid part")
    with (cache/f"part-{part}.npz").open("xb") as f:
        np.savez(f,identity=identity,lo=lo,hi=hi,vectors=vectors,queries=qs,seconds=time.monotonic()-t)
    print("PART_VERIFIED",part,lo,hi,flush=True)


def evaluate(cache):
    import numpy as np
    panel,rows,gold,edges,witnesses,anchors=prepare()
    identity=batch_identity("bge",representation(rows),panel)
    parts=[]
    seconds=0
    for part in range(PARTS):
        with np.load(cache/f"part-{part}.npz",allow_pickle=False) as f:
            lo=len(rows)*part//PARTS
            hi=len(rows)*(part+1)//PARTS
            if str(f["identity"])!=identity or int(f["lo"])!=lo or int(f["hi"])!=hi or f["vectors"].shape!=(hi-lo,384):
                raise ValueError("part identity mismatch")
            parts.append(f["vectors"])
            seconds+=float(f["seconds"])
            if part==0:
                qs=f["queries"]
    vectors=np.concatenate(parts)
    for v,n in ((vectors,len(rows)),(qs,len(panel["tasks"]))):
        if v.shape!=(n,384) or not np.isfinite(v).all() or not np.allclose(np.linalg.norm(v,axis=1),1,atol=1e-5):
            raise ValueError("invalid vector roster")
    raw=index(rows,False)
    normalized=index(rows,True)
    def ref(i):
        return {k:rows[i][k] for k in ("source","id","hint","sha256")}
    results=[]
    for (tid,cohort,query,_,_),q in zip(panel["tasks"],qs):
        clean=cleanup(query)
        expanded=rewrite(query)
        sims=vectors@q
        full=sorted(range(len(rows)),key=lambda i:(-float(sims[i]),i))
        dense=full[:20]
        lexical_rank=lexical(raw,query,"OR")
        expanded_norm=lexical(normalized,expanded,"OR")
        ranks=dict(raw=lexical_rank,clean=lexical(raw,clean,"OR"),
                   expanded=lexical(raw,expanded,"OR"),normalized_clean=lexical(normalized,clean,"OR"),
                   normalized_expanded=expanded_norm,dense=dense,baseline_rrf=fuse(lexical_rank,dense),
                   expanded_rrf=fuse(expanded_norm,dense))
        g=gold.get(tid)
        result=dict(task=tid,cohort=cohort,query=query,expanded=expanded,gold=ref(g) if g is not None else None)
        if tid in anchors:
            a,direction,adj=anchors[tid]
            ranks["anchored"]=anchored(full,a,adj)
            result["anchor"]=dict(ref=ref(a),direction=direction,degree=len(adj[a]),
                witnesses=[{"relation":rel,"grade":grade} for x,y,rel,grade in edges
                    if (x,y)==((a,g) if direction=="forward" else (g,a))])
        result["rankings"]={name:dict(rank=score(r,g) if g is not None else None,top10=[ref(i) for i in r[:10]]) for name,r in ranks.items()}
        results.append(result)
    totals={}
    for cohort in ("en","absent","anchored"):
        group=[r for r in results if ("anchor" in r if cohort=="anchored" else r["cohort"]==cohort)]
        names=set.intersection(*(set(r["rankings"]) for r in group))
        totals[cohort]={name:dict(rank_metrics([r["rankings"][name]["rank"] for r in group]) if cohort!="absent" else {},
            queries_with_candidates=sum(bool(r["rankings"][name]["top10"]) for r in group)) for name in sorted(names)}
    if capture(panel)!=(rows,gold,edges,witnesses):
        raise ValueError("source changed")
    return dict(status="PASS",panel_sha256=hashlib.sha256((ROOT/"006-panel.json").read_bytes()).hexdigest(),
                algorithm_sha256=panel["rewrite_sha256"],rows=len(rows),edges=len(edges),witnesses=witnesses,
                source_unchanged=True,encoding_seconds=seconds,totals=totals,results=results)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model-dir",type=Path,required=True)
    p.add_argument("--cache",type=Path,required=True)
    p.add_argument("--part",type=int,choices=range(PARTS))
    p.add_argument("--receipt",type=Path)
    a=p.parse_args()
    if a.part is not None:
        encode_part(a.model_dir,a.cache,a.part)
        return
    if a.receipt is None:
        p.error("receipt required")
    r=evaluate(a.cache)
    a.receipt.write_text(json.dumps(r,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in r.items() if k!="results"},ensure_ascii=False))


if __name__=="__main__":
    main()
