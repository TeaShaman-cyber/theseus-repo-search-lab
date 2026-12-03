"""Post-hoc diagnosis: frozen 005 query rewriting, no target-aware terms."""
import hashlib
import json
import time
from contextlib import ExitStack
from functools import partial
from pathlib import Path
from collections import Counter

from transfer_015 import load_features, page_with_backfill, append_novel, rank_of, ROOT, ARMS
from structural_retrieval import graph_rank, unique
from rewrite_pilot import cleanup, rewrite
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.multicorpus import federate_search
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256

def run():
    original = json.loads((ROOT/"015-transfer-receipt.json").read_text())
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest=accepted_catalog_sha256(catalog)
    assert digest==original["catalog"]
    rows=[]
    start=time.monotonic()
    with ExitStack() as stack:
        dbs,direct,cones,dom,ws,refs,witnesses=load_features(catalog,stack)
        assert witnesses==original["witnesses"]
        for r in original["results"]:
            if r["budget"]!=50:
                continue
            gold=tuple(r["gold"]) if r["gold"] else None
            for name,query in (("cleanup",cleanup(r["query"])),("rewrite",rewrite(r["query"]))):
                local={s:search_connection(db,query,limit=50,mode="discovery") for s,db in dbs.items()}
                fed=federate_search(tuple((s,partial(list,hits)) for s,hits in local.items()),(),
                    catalog_sha256=digest,limit=350,coverage_query=query)
                assert fed.searched_corpora==7 and not fed.unavailable_corpora
                base=unique((h.source_id,h.hit.declaration_id or h.hit.source_row_id) for h in fed.hits)
                seeds=[k for k in base[:5] if k in refs]
                extras=graph_rank(seeds,direct,"direct",ws)
                page=page_with_backfill(base,extras,20,10)
                full=append_novel(base,extras,10)
                for key in set(page+full)-set(base):
                    hit=search_connection(dbs[key[0]],key[1],mode="evidence",limit=1)
                    assert len(hit)==1 and hit[0].declaration_id==key[1] and hit[0].source_row_id==refs[key][0]
                    assert hashlib.sha256(hit[0].text.encode()).hexdigest()==refs[key][2]
                rows.append(dict(task=r["task"],gold=gold,arm=name,query=query,seeds=seeds,
                    correct_source_seed=bool(gold and any(k[0]==gold[0] for k in seeds)),
                    scoped_rank=rank_of([ (gold[0],h.declaration_id or h.source_row_id) for h in local[gold[0]] ],gold) if gold else None,
                    base=base,extra=extras,ranks={"lexical30":rank_of(base[:30],gold),
                    "direct30":rank_of(page,gold),"lexical_full":rank_of(base,gold),"direct_full":rank_of(full,gold)}))
        for w in witnesses:
            root=Path.home()/".cache/theseus-repo-search/split-v1"/w["artifact"]/w["fingerprint"]
            assert split_projection_sha256(verify_split_projection(root,root.name))==w["projection"]
    summary={}
    for arm in ("cleanup","rewrite"):
        known=[r for r in rows if r["arm"]==arm and r["gold"]]
        summary[arm]={"correct_source_seeds":sum(r["correct_source_seed"] for r in known),
            "scoped":sum(r["scoped_rank"] is not None for r in known),
            "ranks":{k:sum(r["ranks"][k] is not None for r in known) for k in known[0]["ranks"]}}
    return {"status":"PASS","kind":"post-hoc diagnostic","base_sha256":hashlib.sha256((ROOT/"015-transfer-receipt.json").read_bytes()).hexdigest(),"summary":summary,"elapsed_seconds":time.monotonic()-start,"rows":rows}
if __name__=="__main__":
    import sys
    d=run()
    Path(sys.argv[1]).write_text(json.dumps(d,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in d.items() if k!="rows"}))
