"""Opt-in model/representation experiment; source-prefix is not a Lean parser."""
import argparse
import hashlib
import json
import os
import re
import resource
import sqlite3
import time
import urllib.request
from pathlib import Path

from pilot import ROOT, capture, lexical, fuse, score

PLAN = json.loads((ROOT/"002-plan.json").read_text())


def source_prefix(text):
    start = re.search(r"(?m)^[ \t]*(?:private |protected )?(?:theorem|lemma)\s+", text)
    if not start:
        return text
    # Deliberately abstain on earlier unclosed comments, strings and nested tactic terms.
    leading = text[:start.start()]
    if leading.count("/-") != leading.count("-/"):
        return text
    tail = text[start.end():]
    marker = re.search(r":=\s+by\b", tail)
    if not marker:
        return text
    head = tail[:marker.start()]
    if any(head.count(left) != head.count(right) for left,right in ("()", "[]", "{}", "⟨⟩")):
        return text
    if any(token in head for token in ('"', '/-', '--', ':=')):
        return text
    return text[:start.end()+marker.start()].rstrip()


def rank_metrics(ranks):
    return dict(n=len(ranks), **{f"hit_at_{k}":sum(r is not None and r<=k for r in ranks) for k in (1,5,10)},
                mrr_at_10=round(sum(1/r for r in ranks if r is not None and r<=10)/len(ranks),6))


def file_identity(data,kind):
    if kind=="git":
        return hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()
    if kind=="sha256":
        return hashlib.sha256(data).hexdigest()
    raise ValueError("unknown digest")


def verify_bge(path):
    pins=PLAN["models"]["bge"]["files"]
    if {p.name for p in path.iterdir()}!=set(pins):
        raise ValueError("model roster mismatch")
    for name,pin in pins.items():
        kind,digest=pin.split(":")
        if file_identity((path/name).read_bytes(),kind)!=digest:
            raise ValueError("model digest mismatch: "+name)


def fetch_bge(path):
    spec=PLAN["models"]["bge"]
    path.mkdir(exist_ok=False)
    for name,pin in spec["files"].items():
        url=f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{name}"
        with urllib.request.urlopen(url,timeout=40) as response:
            data=response.read(150_000_001)
        kind,digest=pin.split(":")
        if len(data)>150_000_000 or file_identity(data,kind)!=digest:
            raise ValueError("download identity mismatch: "+name)
        (path/name).write_bytes(data)
    verify_bge(path)


class BgeEncoder:
    def __init__(self,path):
        verify_bge(path)
        os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",TOKENIZERS_PARALLELISM="false")
        import torch
        import transformers
        import tokenizers
        from local_user2 import verify_runtime
        verify_runtime(torch.__version__,transformers.__version__,tokenizers.__version__)
        torch.set_num_threads(2)
        self.torch=torch
        self.tokenizer=transformers.AutoTokenizer.from_pretrained(str(path),local_files_only=True,trust_remote_code=False)
        self.model=transformers.AutoModel.from_pretrained(str(path),local_files_only=True,trust_remote_code=False).eval()
    def encode(self,texts,*,query):
        prefix=PLAN["models"]["bge"]["query_prefix"] if query else ""
        x=self.tokenizer([prefix+t for t in texts],truncation=True,max_length=512,padding=True,return_tensors="pt")
        with self.torch.inference_mode():
            h=self.model(**x).last_hidden_state[:,0]
            return self.torch.nn.functional.normalize(h,p=2,dim=1).tolist()


def experiment(model,model_dir,representations):
    import numpy as np
    panel=json.loads((ROOT/"panel.json").read_text())
    if hashlib.sha256((ROOT/"panel.json").read_bytes()).hexdigest()!=PLAN["panel_sha256"]:
        raise ValueError("panel drift")
    cache=Path.home()/".cache/theseus-repo-search"
    rows,gold,witnesses=capture(panel,cache)
    db=sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(path,hint,text,tokenize='unicode61')")
    db.executemany("INSERT INTO docs VALUES(?,?,?)",[(r["path"],r["hint"],r["text"]) for r in rows])
    t=time.monotonic()
    if model=="user2":
        from local_user2 import User2Encoder
        encoder=User2Encoder(model_dir)
    else:
        encoder=BgeEncoder(model_dir)
    load=time.monotonic()-t
    qs=[task[2] for task in panel["tasks"]]
    t=time.monotonic()
    queries=np.asarray([encoder.encode([q],query=True)[0] for q in qs],dtype=np.float32)
    query_wall=time.monotonic()-t
    arms={}
    for rep in representations:
        bodies=[source_prefix(r["text"]) if rep=="prefix" else r["text"] for r in rows]
        texts=[r["path"]+"\n"+r["hint"]+"\n"+body for r,body in zip(rows,bodies)]
        prefix="search_document: " if model=="user2" else ""
        lengths=[len(ids) for ids in encoder.tokenizer([prefix+x for x in texts],truncation=False,verbose=False)["input_ids"]]
        t=time.monotonic()
        vectors=np.asarray([v for i in range(0,len(texts),8) for v in encoder.encode(texts[i:i+8],query=False)],dtype=np.float32)
        wall=time.monotonic()-t
        if vectors.shape!=(240,384) or not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-5):
            raise ValueError("invalid vector roster")
        results=[]
        for task,q in zip(panel["tasks"],queries):
            tid,cohort,query,src,decl=task
            sims=vectors@q
            dense=sorted(range(len(rows)),key=lambda i:(-float(sims[i]),i))[:20]
            hybrid=fuse(lexical(db,query,"OR"),dense)
            r=dict(task=tid,cohort=cohort,top1_cosine=float(sims[dense[0]]),rankings={})
            for name,ranking in (("dense",dense),("rrf",hybrid)):
                r["rankings"][name]={"rank":score(ranking,gold[tid]) if tid in gold else None,
                    "top10":[{k:rows[i][k] for k in ("source","id","sha256")} for i in ranking[:10]]}
            if tid in gold:
                r["gold"]={k:rows[gold[tid]][k] for k in ("source","id","sha256")}
            results.append(r)
        totals={cohort:{name:rank_metrics([r["rankings"][name]["rank"] for r in results if r["cohort"]==cohort])
                         for name in ("dense","rrf")} for cohort in ("en","ru","exact")}
        arms[rep]=dict(changed=sum(b!=r["text"] for b,r in zip(bodies,rows)),truncated=sum(n>512 for n in lengths),
                       input_bytes=sum(len(x.encode()) for x in texts),document_encoding_s=round(wall,3),
                       totals=totals,results=results)
    if (rows,gold,witnesses)!=capture(panel,cache):
        raise ValueError("source changed")
    return dict(status="PASS",model=model,model_load_s=round(load,3),query_batch_s=round(query_wall,3),
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                witnesses=witnesses,source_unchanged=True,arms=arms)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",choices=["user2","bge"],required=True)
    p.add_argument("--model-dir",type=Path,required=True)
    p.add_argument("--receipt",type=Path)
    p.add_argument("--fetch-only",action="store_true")
    a=p.parse_args()
    if a.fetch_only:
        if a.model!="bge":
            p.error("only BGE fetch supported")
        fetch_bge(a.model_dir)
        print("PINNED_BGE_FILES_VERIFIED")
        return
    if not a.receipt:
        p.error("receipt required")
    result=experiment(a.model,a.model_dir,["prefix"] if a.model=="user2" else ["full","prefix"])
    a.receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({**{k:v for k,v in result.items() if k!="arms"},
                      "arms":{n:{k:v for k,v in arm.items() if k!="results"} for n,arm in result["arms"].items()}},ensure_ascii=False))


if __name__=="__main__":
    main()
