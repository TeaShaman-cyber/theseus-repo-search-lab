"""017: post-hoc glossary-guided retrieval; not semantic equivalence."""
import hashlib
import json
import re
import sqlite3
import time
from collections import defaultdict
from contextlib import ExitStack, closing
from pathlib import Path

from normalized_transfer import build_index, rank, coverage, BASE_SHA, BUDGET, ROOT
from rewrite_pilot import cleanup
from transfer_015 import rank_of
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection

# Broad mathematical vocabulary, informed by the failed transfer panel.
# These are retrieval hints, not logical rewrites. No target IDs or source IDs.
GLOSSARY = (
    (("order preserving", "increasing", "monotone", "weak increase"), ("monotone",)),
    (("order reversing", "decreasing", "antitone"), ("antitone",)),
    (("supremum", "least upper bound", "binary join", "binary joins", "suprema"), ("sup","isup","ssup")),
    (("infimum", "greatest lower bound", "infima"), ("inf","iinf","sinf")),
    (("least fixed point", "smallest fixed point"), ("lfp",)),
    (("greatest fixed point", "largest fixed point"), ("gfp",)),
    (("fixed point", "fixed points"), ("fixedpoints","fixedpoint")),
    (("constant", "same element"), ("const",)),
    (("at most one element", "at most one member", "subsingleton"), ("subsingleton",)),
    (("bottom", "least element"), ("bot",)),
    (("top element", "greatest element"), ("top",)),
    (("composition","composing","compose"), ("comp",)),
    (("maps into","maps to"), ("mapsto",)),
    (("galois connection","adjoint"), ("galoisconnection","galois")),
    (("continuous","continuity"), ("continuous","scottcontinuous")),
    (("iterate","iteration","repeated applications"), ("iterate",)),
    (("lifted","lift","lifting"), ("lift","plift")),
    (("projection","projecting"), ("proj","down")),
    (("strictly","strict inequality","less than","greater than"), ("lt",)),
    (("bounded above","upper bound","lies below","at most","lower bound","at least","no greater than"), ("le",)),
    (("exactly when","if and only if","equivalent","equivalence","characterized"), ("iff",)),
    (("equal","equals","coincide","coincides","unchanged"), ("eq",)),
    (("nonempty","inhabited"), ("nonempty",)),
    (("false proposition","false"), ("false",)),
    (("subset","subsets"), ("set","subset")),
    (("difference","removing","subtracting","minus"), ("sub","sdiff")),
    (("subsequence","subsequences"), ("sublist",)),
    (("substitution","substitutions","replacement","replacements"), ("substitution",)),
    (("insertion","insertions","deletion","deletions","deleting"), ("indel","insert","erase")),
    (("edit","edits","editing","transformation","transforming"), ("edit","script")),
    (("single operation","single permitted"), ("step",)),
    (("concatenating","concatenation","compatible sequences"), ("append","trans")),
    (("reversed","reverse","reversing","symmetry"), ("symm","reverse")),
    (("length","lengths","operation count","operation counts"), ("length",)),
    (("zero","vanishes"), ("zero",)),
    (("twice","double","doubling"), ("two","2")),
    (("there exists","exists","existence"), ("exists",)),
    (("pointwise",), ("pointwise",)),
    (("sum","sums","total"), ("sum","add")),
    (("product","products"), ("prod","mul")),
    (("finite","finitely"), ("finite",)),
    (("union",), ("union",)),
    (("intersection",), ("inter",)),
    (("disjoint",), ("disjoint",)),
    (("cardinality",), ("card",)),
)


def concepts(query):
    normalized = " ".join(re.findall(r"\w+",query.casefold()))
    padded = " "+normalized+" "
    return list(dict.fromkeys(names for phrases,names in GLOSSARY
        if any(" "+phrase+" " in padded for phrase in phrases)))


def concept_order(db, roster, groups):
    counts=dict.fromkeys(roster,0)
    for group in groups:
        expr=" OR ".join(f'"{term}"' for term in group)
        for rowid, in db.execute("SELECT rowid FROM docs WHERE docs MATCH ?",(expr,)):
            if rowid in counts:
                counts[rowid]+=1
    return sorted(roster,key=lambda i:-counts[i])


def run():
    base=(ROOT/"015-transfer-receipt.json").read_bytes()
    assert hashlib.sha256(base).hexdigest()==BASE_SHA
    original=json.loads(base)
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest=accepted_catalog_sha256(catalog)
    assert digest==original["catalog"]
    tasks=[r for r in original["results"] if r["budget"]==BUDGET]
    witnesses=original["witnesses"]
    start=time.monotonic()
    rows=[]; by_source=defaultdict(list); identities={}; lookup={}
    dbs={}; results=[]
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
                i=len(rows)+1; row=(i,hint or "",t)
                rows.append(row);by_source[src].append(row)
                identities[i]=(src,rid);lookup[(src,rid)]=i
        assert len(rows)==16610
        pool=stack.enter_context(build_index(rows,True))
        shards={s:stack.enter_context(build_index(rr,True)) for s,rr in by_source.items()}
        setup=time.monotonic()-start
        start=time.monotonic()
        for task in tasks:
            gold=tuple(task["gold"]) if task["gold"] else None
            gold_row=None
            if gold:
                exact=search_connection(dbs[gold[0]],gold[1],limit=1,mode="evidence")
                assert len(exact)==1 and exact[0].declaration_id==gold[1]
                gold_row=lookup[(gold[0],exact[0].source_row_id)]
            groups=concepts(task["query"])
            q=" ".join(dict.fromkeys(t for g in groups for t in g)) if groups else cleanup(task["query"])
            local={s:rank(db,q,BUDGET) for s,db in shards.items()}
            base_order=[i for _,_,i in sorted((j,s,i) for s,rr in local.items() for j,i in enumerate(rr,1))]
            pooled=rank(pool,q,BUDGET*len(shards))
            arms={"pooled":pooled,"coverage":coverage(pool,base_order,q),
                  "concept_coverage":concept_order(pool,base_order,groups) if groups else coverage(pool,base_order,q)}
            assert set(arms["coverage"])==set(arms["concept_coverage"])==set(base_order)
            results.append(dict(task=task["task"],gold=gold,gold_row=identities[gold_row] if gold else None,
                original_query=task["query"],concepts=groups,formal_query=q,
                scoped_rank=rank_of(local[gold[0]],gold_row) if gold else None,
                arms={a:{"rank":rank_of(v,gold_row),"count":len(v),
                          "roster":[identities[i] for i in v]} for a,v in arms.items()}))
        elapsed=time.monotonic()-start
        for w in witnesses:
            root=Path.home()/".cache/theseus-repo-search/split-v1"/w["artifact"]/w["fingerprint"]
            assert split_projection_sha256(verify_split_projection(root,root.name))==w["projection"]
    known=[r for r in results if r["gold"]]
    summary={"glossary_matched":sum(bool(r["concepts"]) for r in known),"scoped":sum(r["scoped_rank"] is not None for r in known),"arms":{}}
    for a in known[0]["arms"]:
        summary["arms"][a]={"hits":{str(k):sum(r["arms"][a]["rank"] is not None and r["arms"][a]["rank"]<=k for r in known)
            for k in (10,30,50,100)},"all":sum(r["arms"][a]["rank"] is not None for r in known),
            "correct_source_top5":sum(any(x[0]==r["gold"][0] for x in r["arms"][a]["roster"][:5]) for r in known),
            "absent_with_candidates":sum(r["arms"][a]["count"]>0 for r in results if not r["gold"])}
    return dict(status="PASS",kind="post-hoc glossary retrieval diagnostic",catalog=digest,base_sha256=BASE_SHA,
                rows=len(rows),setup_seconds=setup,evaluation_seconds=elapsed,summary=summary,results=results)

if __name__=="__main__":
    import sys
    d=run()
    Path(sys.argv[1]).write_text(json.dumps(d,ensure_ascii=False,separators=(",",":"))+"\n")
    print(json.dumps({k:v for k,v in d.items() if k!="results"},ensure_ascii=False))
