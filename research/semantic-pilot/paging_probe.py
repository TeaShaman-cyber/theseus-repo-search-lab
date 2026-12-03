"""012: separate bounded candidate retrieval and displayed result count."""
import hashlib
import json
import sqlite3
import time
from contextlib import ExitStack, closing
from functools import partial
from pathlib import Path

from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.multicorpus import federate_search
from structural_retrieval import SOURCES, PINS, ROOT, unique

def run():
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest=accepted_catalog_sha256(catalog)
    assert digest=="fdf796c6bb7c8870f82d45a576ff19de6cba267c4981d6e0c4d3d27b2dcc5349"
    tasks=[]
    for name,pin in PINS.items():
        raw=(ROOT/name).read_bytes()
        assert hashlib.sha256(raw).hexdigest()==pin
        tasks.extend((name[:3]+":"+t[0],*t[1:]) for t in json.loads(raw)["tasks"] if t[3] in SOURCES or t[1]=="absent")
    assert len(tasks)==38
    results=[]; witnesses=[]
    with ExitStack() as stack:
        dbs={}
        for src in SOURCES:
            item=next(i for i in catalog.corpora if i.source_id==src)
            roots=list((Path.home()/".cache/theseus-repo-search/split-v1"/item.artifact_identity).glob("*/receipt.json"))
            assert len(roots)==1
            root=roots[0].parent
            receipt=verify_split_projection(root,root.name)
            assert receipt["artifact_identity"]==item.artifact_identity and split_projection_sha256(receipt)==item.split_projection_sha256
            dbs[src]=stack.enter_context(closing(sqlite3.connect((root/"search.sqlite").as_uri()+"?mode=ro",uri=True)))
            witnesses.append((src,item.artifact_identity,item.split_projection_sha256,root.name))
        start=time.monotonic()
        for tid,cohort,q,src,decl in tasks:
            gold=(src,decl) if cohort!="absent" else None
            if gold:
                exact=search_connection(dbs[src],decl,limit=1,mode="evidence")
                assert len(exact)==1 and exact[0].declaration_id==decl
            arms={}
            for budget in (20,50):
                local={s:search_connection(db,q,limit=budget,mode="discovery") for s,db in dbs.items()}
                result=federate_search(tuple((s,partial(list,hits)) for s,hits in local.items()),(),catalog_sha256=digest,limit=budget*len(dbs),coverage_query=q)
                assert result.searched_corpora==len(dbs) and not result.unavailable_corpora
                roster=unique((h.source_id,h.hit.declaration_id or h.hit.source_row_id) for h in result.hits)
                pages=[roster[i:i+10] for i in range(0,len(roster),10)]
                assert [v for page in pages for v in page]==roster and len(roster)==len(set(roster))
                arms[str(budget)]=dict(rank=roster.index(gold)+1 if gold in roster else None,
                    count=len(roster),local_counts={s:len(h) for s,h in local.items()},
                    full_roster=roster,pages=len(pages))
            results.append(dict(task=tid,cohort=cohort,gold=gold,arms=arms,
                  prefix20_unchanged=arms["20"]["full_roster"][:20]==arms["50"]["full_roster"][:20]))
        elapsed=time.monotonic()-start
        for src,artifact,projection,fingerprint in witnesses:
            root=Path.home()/".cache/theseus-repo-search/split-v1"/artifact/fingerprint
            assert split_projection_sha256(verify_split_projection(root,root.name))==projection
    known=[r for r in results if r["cohort"]=="en"]
    summary={}
    for b in ("20","50"):
        ranks=[r["arms"][b]["rank"] for r in known]
        summary[b]={"hits":{str(k):sum(v is not None and v<=k for v in ranks) for k in (10,20,50,100)},
                    "all":sum(v is not None for v in ranks),"candidate_total":sum(r["arms"][b]["count"] for r in known),
                    "max_roster":max(r["arms"][b]["count"] for r in known)}
    return dict(status="PASS",catalog=digest,production_revision="ce298b29d9b6c06a2a279eb8788b6e4a1a55d096",pins=PINS,
                witnesses=witnesses,summary=summary,known=len(known),prefix20_changed=sum(not r["prefix20_unchanged"] for r in known),
                evaluation_seconds=elapsed,results=results,source_unchanged=True)
if __name__=="__main__":
    import sys
    d=run()
    Path(sys.argv[1]).write_text(json.dumps(d,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in d.items() if k not in ("results","witnesses")}))
