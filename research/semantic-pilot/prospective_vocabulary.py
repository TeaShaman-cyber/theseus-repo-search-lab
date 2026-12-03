"""018: prospective source-informed transfer of frozen 017 vocabulary."""
import hashlib
import json
import sqlite3
import time
from collections import defaultdict, Counter
from contextlib import ExitStack, closing
from functools import partial
from pathlib import Path

from formal_vocabulary import concepts, concept_order
from normalized_transfer import ROOT, BUDGET, BASE_SHA, build_index, rank, coverage
from rewrite_pilot import cleanup
from transfer_015 import rank_of
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.multicorpus import federate_search

PANEL_SHA = "7ec389578a59ee921822d37991f37b9b545b2540cb09dbf4d64e23092043bd21"
GLOSSARY_SHA = "ff4880d136bcdb966c528fbd1834960c8d6c6a0672d6038085d67c24a6aec35e"

def run():
    raw=(ROOT/"018-panel.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest()==PANEL_SHA
    assert hashlib.sha256((ROOT/"formal_vocabulary.py").read_bytes()).hexdigest()==GLOSSARY_SHA
    panel=json.loads(raw)
    old=(ROOT/"015-transfer-receipt.json").read_bytes()
    assert hashlib.sha256(old).hexdigest()==BASE_SHA
    original=json.loads(old)
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest=accepted_catalog_sha256(catalog)
    assert digest==original["catalog"]==panel["catalog"]
    witnesses=original["witnesses"]
    earlier="\n".join(p.read_text() for p in ROOT.glob("*panel.json") if p.name!="018-panel.json")
    tasks=panel["tasks"]
    assert len(tasks)==22 and len({t[0] for t in tasks})==22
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
            if src in ("mathlib-order","openai-edit-distance"):
                pairs=db.execute("SELECT n.id,s.text FROM nodes n JOIN sources s ON n.source_path=s.source_path AND n.source_start_line=s.source_start_line AND n.source_end_line=s.source_end_line AND s.declaration_hint IN (n.name,substr(n.id,6))").fetchall()
                counts=Counter(n for n,_ in pairs)
                eligible=[n for n,t in pairs if counts[n]==1 and n not in earlier and ("theorem " in t or "lemma " in t)]
                chosen=sorted(eligible,key=lambda n:hashlib.sha256(("018:"+src+":"+n).encode()).digest())[:10]
                assert chosen==[t[2] for t in tasks if t[1]==src]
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
        for tid,src,decl,query in tasks:
            gold=(src,decl) if src else None
            gold_row=None
            if gold:
                exact=search_connection(dbs[src],decl,limit=1,mode="evidence")
                assert len(exact)==1 and exact[0].declaration_id==decl
                gold_row=lookup[(src,exact[0].source_row_id)]
            prod={s:search_connection(db,query,limit=BUDGET,mode="discovery") for s,db in dbs.items()}
            fed=federate_search(tuple((s,partial(list,hits)) for s,hits in prod.items()),(),
                catalog_sha256=digest,limit=BUDGET*len(dbs),coverage_query=query)
            assert fed.searched_corpora==7 and not fed.unavailable_corpora
            raw_order=list(dict.fromkeys(lookup[(h.source_id,h.hit.source_row_id)] for h in fed.hits))
            groups=concepts(query)
            clean=cleanup(query)
            formal=" ".join(dict.fromkeys(t for g in groups for t in g)) if groups else clean
            def local_roster(q):
                local={s:rank(db,q,BUDGET) for s,db in shards.items()}
                return [i for _,_,i in sorted((j,s,i) for s,rr in local.items() for j,i in enumerate(rr,1))]
            clean_roster=local_roster(clean)
            formal_roster=local_roster(formal)
            arms={"raw":raw_order,"clean":coverage(pool,clean_roster,clean),
                  "formal_coverage":coverage(pool,formal_roster,formal),
                  "formal_concepts":concept_order(pool,formal_roster,groups) if groups else coverage(pool,formal_roster,formal),
                  "formal_pooled":rank(pool,formal,BUDGET*len(shards))}
            assert set(arms["formal_coverage"])==set(arms["formal_concepts"])==set(formal_roster)
            results.append(dict(task=tid,source=src,gold=gold,gold_row=identities[gold_row] if gold else None,
                query=query,concepts=groups,formal_query=formal,arms={a:{"rank":rank_of(v,gold_row),
                    "roster":[identities[i] for i in v]} for a,v in arms.items()}))
        elapsed=time.monotonic()-start
        for w in witnesses:
            root=Path.home()/".cache/theseus-repo-search/split-v1"/w["artifact"]/w["fingerprint"]
            assert split_projection_sha256(verify_split_projection(root,root.name))==w["projection"]
    known=[r for r in results if r["gold"]]
    assert len(known)==20
    summary={"glossary_matched":sum(bool(r["concepts"]) for r in known),"arms":{}}
    for a in known[0]["arms"]:
        summary["arms"][a]={"hits":{str(k):sum(r["arms"][a]["rank"] is not None and r["arms"][a]["rank"]<=k for r in known)
            for k in (10,30,50,100)},"all":sum(r["arms"][a]["rank"] is not None for r in known),
            "correct_source_top5":sum(any(x[0]==r["source"] for x in r["arms"][a]["roster"][:5]) for r in known),
            "by_source30":{s:sum(r["source"]==s and r["arms"][a]["rank"] is not None and r["arms"][a]["rank"]<=30 for r in known)
                for s in ("mathlib-order","openai-edit-distance")},
            "absent_with_candidates":sum(bool(r["arms"][a]["roster"]) for r in results if not r["gold"])}
    return dict(status="PASS",catalog=digest,panel_sha256=PANEL_SHA,glossary_sha256=GLOSSARY_SHA,rows=len(rows),
                setup_seconds=setup,evaluation_seconds=elapsed,summary=summary,results=results)

if __name__=="__main__":
    import sys
    d=run()
    Path(sys.argv[1]).write_text(json.dumps(d,ensure_ascii=False,separators=(",",":"))+"\n")
    print(json.dumps({k:v for k,v in d.items() if k!="results"},ensure_ascii=False))
