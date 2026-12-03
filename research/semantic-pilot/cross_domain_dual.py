"""019: fixed dual-route retrieval across three non-development domains."""
import hashlib
import json
import sqlite3
import subprocess
import time
from collections import defaultdict, Counter
from contextlib import ExitStack, closing
from functools import partial
from pathlib import Path

from formal_vocabulary import concepts
from normalized_transfer import ROOT, BASE_SHA, build_index, rank, coverage
from prospective_vocabulary import GLOSSARY_SHA
from rewrite_pilot import cleanup
from dual_route import alternate
from compact_receipt import pack, unpack
from transfer_015 import rank_of
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.multicorpus import federate_search

PANEL_SHA = "bd05f171adbcea42575dd7ed74ebfab3b2c035706c9baf331abdb7ef17e0cc4e"
OLD_SHA = "017d75a2fd719d6a3cd7d4120b3e2180f6639abf3ceb48a39ecaabe85507e78e"
NORMALIZED_SHA = "b9eb1bee7e5f5d0f7d598e8aa6eb58136bf05bb1e431dcab381da6c0719e7e25"
TARGETS = ("theseus-digamma","decreasing-diagrams-complete","openai-long-gaps")
BUDGET = 50
CAP = 350

def summarize(results):
    known = [r for r in results if r["gold"]]
    result = {}
    for arm in known[0]["arms"]:
        total = {
            "hits": {str(k):sum(r["arms"][arm]["rank"] is not None and r["arms"][arm]["rank"] <= k for r in known)
                      for k in (5,10,30,50,100,350)},
            "all":sum(r["arms"][arm]["rank"] is not None for r in known),
            "slots":sum(len(r["arms"][arm]["roster"]) for r in known),
            "gains": [r["task"] for r in known if r["arms"][arm]["rank"] is not None and r["arms"]["raw"]["rank"] is None],
            "losses": [r["task"] for r in known if r["arms"][arm]["rank"] is None and r["arms"]["raw"]["rank"] is not None],
            "correct_source_top5":sum(any(k[0]==r["source"] for k in r["arms"][arm]["roster"][:5]) for r in known),
            "absent_with_candidates":sum(bool(r["arms"][arm]["roster"]) for r in results if not r["gold"]),
        }
        if "seeds" in known[0]["arms"][arm]:
            total.update(bound_seed_queries=sum(bool(r["arms"][arm]["seeds"]) for r in known),
                         correct_source_bound_seed_queries=sum(any(s[0]==r["source"] for s in r["arms"][arm]["seeds"]) for r in known),
                         bound_seed_count=sum(len(r["arms"][arm]["seeds"]) for r in known))
        result[arm] = total
    return result

def retrospective():
    raw = (ROOT/"018-prospective-receipt.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest()==OLD_SHA
    old = json.loads(raw)
    results = []
    for r in old["results"]:
        g = tuple(r["gold_row"]) if r["gold_row"] else None
        a,b = (list(map(tuple,r["arms"][key]["roster"])) for key in ("raw","formal_coverage"))
        rosters = {"raw":a,"formal":b,"dual350":alternate(a,b,CAP),"union":list(dict.fromkeys(a+b))}
        results.append({**{k:r[k] for k in ("task","source","gold","gold_row")},
                        "arms":{k:{"rank":rank_of(v,g),"roster":v} for k,v in rosters.items()}})
    return {"summary":summarize(results),"results":results}

def run():
    raw = (ROOT/"019-panel.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest()==PANEL_SHA
    assert hashlib.sha256((ROOT/"formal_vocabulary.py").read_bytes()).hexdigest()==GLOSSARY_SHA
    assert hashlib.sha256((ROOT/"normalized_transfer.py").read_bytes()).hexdigest()==NORMALIZED_SHA
    panel=json.loads(raw)
    base=(ROOT/"015-transfer-receipt.json").read_bytes()
    assert hashlib.sha256(base).hexdigest()==BASE_SHA
    old=json.loads(base)
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest=accepted_catalog_sha256(catalog)
    assert digest==old["catalog"]==panel["catalog"]
    witnesses=old["witnesses"]
    earlier="\n".join(p.read_text() for p in ROOT.glob("*panel.json") if p.name!="019-panel.json")
    earlier+=subprocess.check_output(["git","show","4d69ac20197eb7ac7a40a01379b8e8006d983210:research/semantic-pilot/014-panel.json"],text=True)
    tasks=panel["tasks"]
    assert len(tasks)==20 and len({t[0] for t in tasks})==20
    start=time.monotonic()
    rows=[]; by_source=defaultdict(list); identities={}; lookup={}
    dbs={}; results=[]; possible=defaultdict(list); binding_cache={}; source_hash={}
    with ExitStack() as stack:
        for w in witnesses:
            src=w["source"]
            item=next(i for i in catalog.corpora if i.source_id==src)
            root=Path.home()/".cache/theseus-repo-search/split-v1"/w["artifact"]/w["fingerprint"]
            rec=verify_split_projection(root,root.name)
            assert rec["artifact_identity"]==item.artifact_identity and split_projection_sha256(rec)==item.split_projection_sha256==w["projection"]
            db=stack.enter_context(closing(sqlite3.connect((root/"search.sqlite").as_uri()+"?mode=ro",uri=True)))
            dbs[src]=db
            pairs=db.execute("SELECT n.id,s.id,s.text FROM nodes n JOIN sources s ON n.source_path=s.source_path AND n.source_start_line=s.source_start_line AND n.source_end_line=s.source_end_line AND s.declaration_hint IN (n.name,substr(n.id,6))").fetchall()
            counts=Counter(n for n,_,_ in pairs)
            for n,rid,_ in pairs:
                if counts[n]==1:
                    possible[(src,rid)].append(n)
            if src in TARGETS:
                eligible=[n for n,_,t in pairs if counts[n]==1 and n not in earlier and ("theorem " in t or "lemma " in t)]
                chosen=sorted(eligible,key=lambda n:hashlib.sha256(("019:"+src+":"+n).encode()).digest())[:6]
                assert chosen==[t[2] for t in tasks if t[1]==src], src
            for rid,hint,t,sha in db.execute("SELECT id,declaration_hint,text,content_sha256 FROM sources ORDER BY source_path,source_start_line,id"):
                assert hashlib.sha256(t.encode()).hexdigest()==sha
                i=len(rows)+1; row=(i,hint or "",t)
                rows.append(row);by_source[src].append(row)
                identities[i]=(src,rid);lookup[(src,rid)]=i;source_hash[(src,rid)]=sha
        assert len(rows)==16610
        pool=stack.enter_context(build_index(rows,True))
        shards={s:stack.enter_context(build_index(rr,True)) for s,rr in by_source.items()}
        setup=time.monotonic()-start
        start=time.monotonic()
        def binding(key):
            if key not in binding_cache:
                candidates=possible.get(key,[])
                answer=None
                if len(candidates)==1:
                    hit=search_connection(dbs[key[0]],candidates[0],limit=1,mode="evidence")
                    if len(hit)==1 and hit[0].declaration_id==candidates[0] and hit[0].source_row_id==key[1] and hit[0].text is not None:
                        assert hashlib.sha256(hit[0].text.encode()).hexdigest()==source_hash[key]
                        answer=(key[0],candidates[0])
                binding_cache[key]=answer
            return binding_cache[key]
        for tid,src,decl,query in tasks:
            gold=(src,decl) if src else None
            gold_row=None
            if gold:
                exact=search_connection(dbs[src],decl,limit=1,mode="evidence")
                assert len(exact)==1 and exact[0].declaration_id==decl
                gold_row=(src,exact[0].source_row_id)
                assert binding(gold_row)==gold
            prod={s:search_connection(db,query,limit=BUDGET,mode="discovery") for s,db in dbs.items()}
            groups=concepts(query)
            formal=" ".join(dict.fromkeys(t for g in groups for t in g)) if groups else cleanup(query)
            local={s:rank(db,formal,BUDGET) for s,db in shards.items()}
            def raw_roster(budget):
                fed=federate_search(tuple((s,partial(list,hits[:budget])) for s,hits in prod.items()),(),
                    catalog_sha256=digest,limit=budget*len(dbs),coverage_query=query)
                assert fed.searched_corpora==7 and not fed.unavailable_corpora
                return list(dict.fromkeys((h.source_id,h.hit.source_row_id) for h in fed.hits))
            def formal_roster(budget):
                order=[i for _,_,i in sorted((j,s,i) for s,rr in local.items() for j,i in enumerate(rr[:budget],1))]
                return [identities[i] for i in coverage(pool,order,formal)]
            a,b=raw_roster(BUDGET),formal_roster(BUDGET)
            half_a,half_b=raw_roster(25),formal_roster(25)
            union=list(dict.fromkeys(a+b))
            arms={"raw":a,"formal":b,"dual350":alternate(a,b,CAP),
                  "dual25x2":alternate(half_a,half_b,CAP),"union":union}
            assert arms["dual350"]==alternate(a,b,700)[:CAP]
            assert set(arms["dual350"])<=set(union)
            assert union[:len(a)]==a and set(union)==set(a)|set(b)
            assert len(arms["dual25x2"])<=350
            results.append(dict(task=tid,source=src,gold=gold,gold_row=gold_row,
                query=query,concepts=groups,formal_query=formal,
                raw_slots=len(a),formal_slots=len(b),half_raw_slots=len(half_a),half_formal_slots=len(half_b),
                arms={k:{"rank":rank_of(v,gold_row),"roster":v,
                         "seeds":list(dict.fromkeys(z for key in v[:5] if (z:=binding(key)) is not None))}
                      for k,v in arms.items()}))
        elapsed=time.monotonic()-start
        for w in witnesses:
            root=Path.home()/".cache/theseus-repo-search/split-v1"/w["artifact"]/w["fingerprint"]
            assert split_projection_sha256(verify_split_projection(root,root.name))==w["projection"]
    known=[r for r in results if r["gold"]]
    assert len(known)==18
    return dict(status="PASS",catalog=digest,panel_sha256=PANEL_SHA,glossary_sha256=GLOSSARY_SHA,
                rows=len(rows),setup_seconds=setup,evaluation_seconds=elapsed,glossary_matched=sum(bool(r["concepts"]) for r in known),
                summary=summarize(results),results=results,retrospective_018=retrospective())

if __name__=="__main__":
    import sys
    d=run()
    # JSON-normalize tuple identities before compression, keeping the full replayable rosters.
    d=json.loads(json.dumps(d,ensure_ascii=False,allow_nan=False))
    compressed=pack(d)
    assert unpack(compressed)==d
    Path(sys.argv[1]).write_text(json.dumps(compressed,ensure_ascii=False,separators=(",",":"))+"\n")
    print(json.dumps({k:v for k,v in d.items() if k not in ("results","retrospective_018")},ensure_ascii=False))
    print("RETROSPECTIVE_018",json.dumps(d["retrospective_018"]["summary"],ensure_ascii=False))
