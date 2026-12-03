"""Research-only query-label-blind lexical reformulation and name indexing."""
import argparse
import hashlib
import json
import re
import sqlite3
from pathlib import Path

from graph_pilot import capture, representation, batch_identity
from pilot import ROOT, lexical, fuse, score
from ablation import BgeEncoder, rank_metrics

STOP = frozenset("a an the of at on in to for from by with as is are was were be been being has have had does do did it its this that these those which who what when where how can could would should must will gives given find theorem lemma prove proof showing show".split())
# Fixed general mathematical vocabulary, not corpus-specific declaration names.
GROUPS = (
    "derivative derivatives differentiate differentiable differentiation deriv",
    "equivalent equivalence iff",
    "equal equality equals eq",
    "every all forall",
    "exists existence existential",
    "zero vanishes vanish vanishing",
    "positive positivity pos",
    "nonnegative nonneg",
    "negative neg",
    "bound bounded bounds",
    "inequality inequalities le lt",
    "successor subsequent next succ",
    "constant const",
    "function map mapping",
    "sum summation",
    "product multiplication mul",
    "difference subtraction sub",
    "division divide div",
    "square squared sq",
    "square_root sqrt",
    "commute commutes commutative comm",
    "preserve preserves preserved invariant",
    "fixed stationary stable stability stabilization",
)


def cleanup(query):
    return " ".join(dict.fromkeys(t.casefold() for t in re.findall(r"\w+",query) if t.casefold() not in STOP))


def rewrite(query):
    words=cleanup(query).split()
    original=set(words)
    for group in GROUPS:
        terms=group.split()
        if original.intersection(terms):
            words.extend(terms)
    return " ".join(dict.fromkeys(words))


def identifier_words(name):
    name=re.sub(r"([A-Z]+)([A-Z][a-z])",r"\1 \2",name)
    name=re.sub(r"([a-z0-9])([A-Z])",r"\1 \2",name)
    return " ".join(t.casefold() for t in re.findall(r"[^\W_]+",name))


def index(rows, normalized):
    db=sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(path,hint,text,aliases,tokenize='unicode61')")
    db.executemany("INSERT INTO docs VALUES(?,?,?,?)",[(r["path"],r["hint"],r["text"],identifier_words(r["hint"]) if normalized else "") for r in rows])
    return db


def experiment(model_dir,cache):
    import numpy as np
    base=json.loads((ROOT/"003-panel.json").read_text())
    panel=json.loads((ROOT/"005-panel.json").read_text())
    if hashlib.sha256((ROOT/"003-panel.json").read_bytes()).hexdigest()!=panel["base_panel_sha256"]:
        raise ValueError("base panel identity mismatch")
    rows,base_gold,edges,witnesses=capture(base)
    calibration=json.loads((ROOT/"003-bge-receipt.json").read_text())
    if witnesses!=calibration["witnesses"]:
        raise ValueError("source roster mismatch")
    identity=batch_identity("bge",representation(rows),base)
    parts=[]
    for part in range(3):
        with np.load(cache/("bge-"+str(part)+".npz"),allow_pickle=False) as f:
            lo=len(rows)*part//3
            hi=len(rows)*(part+1)//3
            if str(f["identity"])!=identity or int(f["lo"])!=lo or int(f["hi"])!=hi or f["vectors"].shape!=(hi-lo,384):
                raise ValueError("vector part mismatch")
            parts.append(f["vectors"])
    vectors=np.concatenate(parts)
    if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-5):
        raise ValueError("invalid vector roster")
    raw=index(rows,False)
    normalized=index(rows,True)
    targets=[]
    for tid,cohort,query,source,hint in panel["tasks"]:
        found=[i for i,r in enumerate(rows) if r["source"]==source and r["hint"]==hint] if hint is not None else []
        if hint is not None and len(found)!=1:
            raise ValueError("ambiguous gold "+tid)
        targets.append(found[0] if found else None)
    encoder=BgeEncoder(model_dir)
    def ref(i):
        return {k:rows[i][k] for k in ("source","id","hint","sha256")}
    results=[]
    for (tid,cohort,query,source,hint),gold in zip(panel["tasks"],targets):
        cleaned=cleanup(query)
        expanded=rewrite(query)
        q=np.asarray(encoder.encode([query],query=True)[0],dtype=np.float32)
        if q.shape!=(384,) or not np.isfinite(q).all() or not np.isclose(np.linalg.norm(q),1,atol=1e-5):
            raise ValueError("invalid query vector")
        sims=vectors@q
        dense=sorted(range(len(rows)),key=lambda i:(-float(sims[i]),i))[:20]
        lexical_rank=lexical(raw,query,"OR")
        expanded_norm=lexical(normalized,expanded,"OR")
        ranks=dict(raw=lexical_rank,clean=lexical(raw,cleaned,"OR"),
                   expanded=lexical(raw,expanded,"OR"),normalized_clean=lexical(normalized,cleaned,"OR"),
                   normalized_expanded=expanded_norm,dense=dense,baseline_rrf=fuse(lexical_rank,dense),
                   expanded_rrf=fuse(expanded_norm,dense))
        results.append(dict(task=tid,cohort=cohort,query=query,cleaned=cleaned,expanded=expanded,
                            gold=ref(gold) if gold is not None else None,
                            rankings={name:dict(rank=score(r,gold) if gold is not None else None,
                                top10=[ref(i) for i in r[:10]]) for name,r in ranks.items()}))
    totals={}
    for cohort in ("positive","absent","unjudged"):
        group=[r for r in results if r["cohort"]==cohort]
        totals[cohort]={name:dict(rank_metrics([r["rankings"][name]["rank"] for r in group]) if cohort=="positive" else {},
                         queries_with_candidates=sum(bool(r["rankings"][name]["top10"]) for r in group))
                        for name in group[0]["rankings"]}
    if capture(base)!=(rows,base_gold,edges,witnesses):
        raise ValueError("source changed")
    return dict(status="PASS",panel_sha256=hashlib.sha256((ROOT/"005-panel.json").read_bytes()).hexdigest(),
                algorithm_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                source_unchanged=True,rows=len(rows),totals=totals,results=results)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model-dir",type=Path,required=True)
    p.add_argument("--cache",type=Path,required=True)
    p.add_argument("--receipt",type=Path,required=True)
    a=p.parse_args()
    result=experiment(a.model_dir,a.cache)
    a.receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k!="results"},ensure_ascii=False))


if __name__=="__main__":
    main()
