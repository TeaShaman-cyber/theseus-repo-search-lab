"""Research-only matched-pool one-hop typed dependency ablation (#303)."""
import argparse
import csv
import hashlib
import json
import sqlite3
import time
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

from pilot import ROOT, lexical, fuse, score
from ablation import source_prefix, rank_metrics, BgeEncoder
from theseus_repo_search.accepted_catalog import accepted_catalog_sha256, load_accepted_catalog
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256

GRADES = {"value_dependency":"ELABORATED_VALUE_DEPENDENCY",
          "type_dependency":"ELABORATED_TYPE_DEPENDENCY"}


def typed_adjacency(edges):
    f, r = defaultdict(set), defaultdict(set)
    for a,b,relation,grade in edges:
        if a is None or b is None or a==b or GRADES.get(relation)!=grade or relation not in GRADES:
            continue
        f[a].add(b)
        r[b].add(a)
    return dict(f),dict(r)


def graph_rank(seeds,adj):
    totals=defaultdict(float)
    for rank,seed in enumerate(seeds[:5],1):
        neighbors=adj.get(seed,set())
        for node in sorted(neighbors):
            totals[node]+=1/(rank*len(neighbors))
    return sorted(totals,key=lambda i:(-totals[i],i))[:20]


def expand(base,adj):
    candidates=graph_rank(base,adj)
    return fuse(base,candidates) if candidates else base[:20]


def revision_column(conn):
    columns={r[1] for r in conn.execute("PRAGMA table_info(sources)")}
    allowed=columns & {"source_commit","source_revision"}
    if len(allowed)!=1:
        raise ValueError("ambiguous or missing source revision column")
    return allowed.pop()


def capture(panel):
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    if accepted_catalog_sha256(catalog)!=panel["catalog"]:
        raise ValueError("catalog mismatch")
    cache=Path.home()/".cache/theseus-repo-search"
    rows,gold,edges,witnesses=[],{},[],[]
    for source,paths in panel["scope"].items():
        item=next(i for i in catalog.corpora if i.source_id==source)
        receipts=sorted((cache/"split-v1"/item.artifact_identity).glob("*/receipt.json"))
        if len(receipts)!=1:
            raise ValueError("projection roster mismatch")
        root=receipts[0].parent
        receipt=verify_split_projection(root,root.name)
        if receipt["artifact_identity"]!=item.artifact_identity or split_projection_sha256(receipt)!=item.split_projection_sha256:
            raise ValueError("projection identity mismatch")
        start=len(rows)
        binding=defaultdict(list)
        with closing(sqlite3.connect((root/"search.sqlite").as_uri()+"?mode=ro",uri=True)) as conn:
            revision=revision_column(conn)
            for path in paths:
                for rid,rev,hint,body,digest,lo,hi in conn.execute(
                    f"SELECT id,{revision},declaration_hint,text,content_sha256,source_start_line,source_end_line FROM sources WHERE source_path=? ORDER BY id",(path,)):
                    if hashlib.sha256(body.encode()).hexdigest()!=digest:
                        raise ValueError("source digest mismatch")
                    idx=len(rows)
                    rows.append(dict(source=source,path=path,id=rid,revision=rev,hint=hint or "",text=body,sha256=digest))
                    ns=conn.execute("SELECT id FROM nodes WHERE source_path=? AND source_start_line=? AND source_end_line=? AND (name=? OR id=?)",
                                    (path,lo,hi,hint,"lean:"+str(hint))).fetchall()
                    if len(ns)==1:
                        binding[ns[0][0]].append(idx)
            lookup={r["id"]:i for i,r in enumerate(rows[start:],start)}
            for tid,cohort,query,src,decl in panel["tasks"]:
                if src!=source:
                    continue
                hits=search_connection(conn,decl,mode="evidence",limit=1)
                if len(hits)!=1 or hits[0].declaration_id!=decl or hits[0].source_row_id not in lookup:
                    raise ValueError("unbound gold "+tid)
                i=lookup[hits[0].source_row_id]
                if hits[0].text!=rows[i]["text"] or binding[decl]!=[i]:
                    raise ValueError("gold identity mismatch "+tid)
                gold[tid]=i
        unique={n:indices[0] for n,indices in binding.items() if len(indices)==1}
        with (root/"nodes.csv").open(newline="",encoding="utf-8") as f:
            ids={r["node_key"]:r["id"] for r in csv.DictReader(f)}
        start_edges=len(edges)
        with (root/"edges.csv").open(newline="",encoding="utf-8") as f:
            for edge in csv.DictReader(f):
                a=unique.get(ids[edge["source_key"]])
                b=unique.get(ids[edge["target_key"]])
                relation,grade=edge["relation"],edge["evidence_grade"]
                if a is not None and b is not None and a!=b and relation in GRADES and GRADES[relation]==grade:
                    edges.append((a,b,relation,grade))
        witnesses.append(dict(source=source,artifact=item.artifact_identity,projection=item.split_projection_sha256,
                              fingerprint=root.name,rows=len(rows)-start,bound_rows=len(unique),
                              edges=dict(Counter(e[2] for e in edges[start_edges:]))))
    if len(rows)!=panel["expected_rows"] or len(gold)!=19:
        raise ValueError("frozen roster mismatch: "+str((len(rows),len(gold))))
    return rows,gold,sorted(set(edges)),witnesses


def representation(rows):
    return [r["path"]+"\n"+r["hint"]+"\n"+source_prefix(r["text"]) for r in rows]


def batch_identity(model, texts, panel):
    return hashlib.sha256(json.dumps([model, panel, texts],ensure_ascii=False).encode()).hexdigest()


def encode_part(model,model_dir,cache,part):
    import numpy as np
    panel=json.loads((ROOT/"003-panel.json").read_text())
    rows,_,_,_=capture(panel)
    texts=representation(rows)
    identity=batch_identity(model,texts,panel)
    if not 0<=part<3:
        raise ValueError("invalid part")
    lo=len(rows)*part//3
    hi=len(rows)*(part+1)//3
    if model=="user2":
        from local_user2 import User2Encoder
        encoder=User2Encoder(model_dir)
    else:
        encoder=BgeEncoder(model_dir)
    t=time.monotonic()
    encoded=[]
    for i in range(lo,hi,8):
        encoded.extend(encoder.encode(texts[i:min(i+8,hi)],query=False))
    vectors=np.asarray(encoded,dtype=np.float32)
    qs=np.asarray([encoder.encode([task[2]],query=True)[0] for task in panel["tasks"]],dtype=np.float32) if part==0 else np.empty((0,384),dtype=np.float32)
    if vectors.shape!=(hi-lo,384) or not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-5):
        raise ValueError("invalid part")
    target=cache/(model+"-"+str(part)+".npz")
    if target.exists():
        raise ValueError("part already exists")
    with target.open("xb") as f:
        np.savez(f,identity=identity,lo=lo,hi=hi,vectors=vectors,queries=qs,seconds=time.monotonic()-t)
    print("PART_VERIFIED",part,lo,hi,flush=True)


def experiment(model,cache):
    import numpy as np
    panel=json.loads((ROOT/"003-panel.json").read_text())
    rows,gold,edges,witnesses=capture(panel)
    forward,reverse=typed_adjacency(edges)
    texts=representation(rows)
    identity=batch_identity(model,texts,panel)
    parts=[]
    wall=0
    for part in range(3):
        with np.load(cache/(model+"-"+str(part)+".npz"),allow_pickle=False) as saved:
            lo=len(rows)*part//3
            hi=len(rows)*(part+1)//3
            if str(saved["identity"])!=identity or int(saved["lo"])!=lo or int(saved["hi"])!=hi or saved["vectors"].shape!=(hi-lo,384):
                raise ValueError("part identity mismatch")
            parts.append(saved["vectors"])
            wall+=float(saved["seconds"])
            if part==0:
                queries=saved["queries"]
    vectors=np.concatenate(parts)
    if vectors.shape!=(len(rows),384) or queries.shape!=(len(panel["tasks"]),384) or not np.isfinite(vectors).all() or not np.isfinite(queries).all() or not np.allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-5) or not np.allclose(np.linalg.norm(queries,axis=1),1,atol=1e-5):
        raise ValueError("invalid vector roster")
    db=sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(path,hint,text,tokenize='unicode61')")
    db.executemany("INSERT INTO docs VALUES(?,?,?)",[(r["path"],r["hint"],r["text"]) for r in rows])
    results=[]
    for (tid,cohort,query,src,decl),q in zip(panel["tasks"],queries):
        lexical_rank=lexical(db,query,"OR")
        sims=vectors@q
        dense=sorted(range(len(rows)),key=lambda i:(-float(sims[i]),i))[:20]
        base=fuse(lexical_rank,dense)
        rankings={"lexical":lexical_rank,"dense":dense,"rrf":base,
                  "forward":expand(base,forward),"reverse":expand(base,reverse)}
        def identity(i):
            return {k:rows[i][k] for k in ("source","id","sha256")}
        result=dict(task=tid,cohort=cohort,top1_cosine=float(sims[dense[0]]),
                    rankings={name:dict(rank=score(ranking,gold[tid]) if tid in gold else None,
                                       top10=[identity(i) for i in ranking[:10]])
                              for name,ranking in rankings.items()},
                    seeds=[identity(i) for i in base[:5]])
        if tid in gold:
            result["gold"]=identity(gold[tid])
            result["graph_witnesses"]={direction:[dict(seed=identity(s),target=identity(gold[tid]),relation=rel,grade=grade)
                for a,b,rel,grade in edges for s in base[:5]
                if (a,b)==((s,gold[tid]) if direction=="forward" else (gold[tid],s))]
                for direction in ("forward","reverse")}
        results.append(result)
    totals={cohort:{name:rank_metrics([r["rankings"][name]["rank"] for r in results if r["cohort"]==cohort])
                         for name in ("lexical","dense","rrf","forward","reverse")} for cohort in ("en","structural")}
    if (rows,gold,edges,witnesses)!=capture(panel):
        raise ValueError("source changed")
    return dict(status="PASS",model=model,panel_sha256=hashlib.sha256((ROOT/"003-panel.json").read_bytes()).hexdigest(),
                rows=len(rows),edges=dict(Counter(e[2] for e in edges)),witnesses=witnesses,source_unchanged=True,
                batch_encode_and_query_s=round(wall,3),
                totals=totals,results=results)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",choices=["bge","user2"],required=True)
    p.add_argument("--model-dir",type=Path,required=True)
    p.add_argument("--receipt",type=Path)
    p.add_argument("--cache",type=Path,required=True)
    p.add_argument("--part",type=int)
    a=p.parse_args()
    if a.part is not None:
        encode_part(a.model,a.model_dir,a.cache,a.part)
        return
    if a.receipt is None:
        p.error("receipt required")
    result=experiment(a.model,a.cache)
    a.receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k!="results"},ensure_ascii=False))

if __name__=="__main__":
    main()
