"""020: post-hoc additive structural continuation from 019 verified seeds."""
import hashlib
import json
import time
from contextlib import ExitStack
from pathlib import Path

from compact_receipt import pack, unpack
from structural_retrieval import ROOT, graph_rank
from transfer_015 import load_features, append_novel, rank_of
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection

RECEIPT_SHA="b33eba69b02177d718685a841650ee55c3dff44d2ed5a195f2098817c51a14e0"

def run():
    raw=(ROOT/"019-dual-receipt.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest()==RECEIPT_SHA
    previous=unpack(json.loads(raw))
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest=accepted_catalog_sha256(catalog)
    assert digest==previous["catalog"]
    start=time.monotonic()
    results=[]
    with ExitStack() as stack:
        dbs,direct,cones,dom,ws,refs,witnesses=load_features(catalog,stack)
        setup=time.monotonic()-start
        start=time.monotonic()
        for task in previous["results"]:
            gold=tuple(task["gold_row"]) if task["gold_row"] else None
            union=list(map(tuple,task["arms"]["union"]["roster"]))
            arms={"union":{"rank":rank_of(union,gold),"roster":union}}
            for seed_route in ("raw","dual350"):
                seeds=list(map(tuple,task["arms"][seed_route]["seeds"]))
                assert len(seeds)<=5 and all(s in refs for s in seeds)
                for mode,features in (("direct",direct),("closure",cones)):
                    candidates=graph_rank(seeds,features,mode,ws)
                    rows=[]
                    for key in candidates:
                        rowid,hint,sha,revision=refs[key]
                        hit=search_connection(dbs[key[0]],key[1],limit=1,mode="evidence")
                        assert len(hit)==1 and hit[0].declaration_id==key[1]
                        assert hit[0].source_row_id==rowid and hit[0].text is not None
                        assert hashlib.sha256(hit[0].text.encode()).hexdigest()==sha
                        rows.append((key[0],rowid))
                    roster=append_novel(union,rows,10)
                    assert roster[:len(union)]==union
                    assert len(roster)==len(set(roster)) and len(roster)<=len(union)+10
                    arms[seed_route+"_"+mode]=dict(rank=rank_of(roster,gold),roster=roster,
                        seeds=seeds,graph_candidates=candidates,graph_rows=rows,
                        added=roster[len(union):])
            results.append(dict(task=task["task"],gold=task["gold"],gold_row=gold,arms=arms))
        elapsed=time.monotonic()-start
        for w in witnesses:
            root=Path.home()/".cache/theseus-repo-search/split-v1"/w["artifact"]/w["fingerprint"]
            assert split_projection_sha256(verify_split_projection(root,root.name))==w["projection"]
    known=[r for r in results if r["gold"]]
    assert len(known)==18
    summary={}
    for arm in known[0]["arms"]:
        summary[arm]=dict(all=sum(r["arms"][arm]["rank"] is not None for r in known),
            gained=[r["task"] for r in known if r["arms"][arm]["rank"] is not None and r["arms"]["union"]["rank"] is None],
            lost=[r["task"] for r in known if r["arms"][arm]["rank"] is None and r["arms"]["union"]["rank"] is not None],
            additional_rows=sum(len(r["arms"][arm].get("added",[])) for r in known),
            queries_with_additions=sum(bool(r["arms"][arm].get("added")) for r in known))
        assert not summary[arm]["lost"]
    return dict(status="PASS",kind="post-hoc additive graph diagnostic",catalog=digest,
                previous_receipt_sha256=RECEIPT_SHA,setup_seconds=setup,evaluation_seconds=elapsed,
                witnesses=witnesses,summary=summary,results=results)

if __name__=="__main__":
    import sys
    d=json.loads(json.dumps(run(),ensure_ascii=False,allow_nan=False))
    p=pack(d)
    assert unpack(p)==d
    Path(sys.argv[1]).write_text(json.dumps(p,ensure_ascii=False,separators=(",",":"))+"\n")
    print(json.dumps({k:v for k,v in d.items() if k not in ("witnesses","results")},ensure_ascii=False))
