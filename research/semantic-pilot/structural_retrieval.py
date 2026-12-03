"""011: local full-projection CLI retrieval + dependency expansion, not H1-H3."""
import csv
import hashlib
import json
import math
import sqlite3
import time
from collections import Counter
from contextlib import ExitStack, closing
from pathlib import Path
from functools import partial

from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.multicorpus import federate_search
from graph_pilot import revision_column

ROOT = Path(__file__).parent
SOURCES = ("fixing-the-fixpoint","provenance-lean","theseus-digamma","decreasing-diagrams-complete","openai-long-gaps")
PINS = {"003-panel.json":"a98a127a86ff78aea586da5c5a8015ea69f46a89d76cad91767a3076382a3bf2",
        "006-panel.json":"d4f8c0968593ac063e20f8f8dcaa498196c22617d982ecbb251103c75f45a092"}
ARMS = ("direct","closure","containment","idf","reverse")

def closure(root,adj):
    seen={root}
    todo=list(adj.get(root,()))
    while todo:
        n=todo.pop()
        if n not in seen:
            seen.add(n)
            todo.extend(adj.get(n,())-seen if isinstance(adj.get(n),set) else ())
    return seen-{root}

def weights(features):
    df=Counter(x for s in features.values() for x in s)
    return {x:1+math.log((len(features)+1)/(n+1)) for x,n in df.items()}

def similarity(a,b,mode,w):
    if not a or not b:
        return None
    if mode=="containment":
        return len(a&b)/len(a)
    if mode=="idf":
        return math.fsum(w[x] for x in sorted(a&b))/math.fsum(w[x] for x in sorted(a|b))
    return len(a&b)/len(a|b)

def graph_rank(seeds,features,mode,ws):
    scores={}
    for rank,seed in enumerate(seeds[:5],1):
        a=features.get(seed,set())
        if not a:
            continue
        candidates=[]
        for key,b in features.items():
            if key[0]!=seed[0] or key==seed:
                continue
            s=similarity(a,b,mode,ws.get(seed[0],{}))
            if s:
                candidates.append((s,key))
        # Compare local similarity only within each seed's artifact.
        for j,(_,key) in enumerate(sorted(candidates,key=lambda x:(-x[0],x[1]))[:20],1):
            scores[key]=scores.get(key,0)+1/((60+j)*rank)
    return sorted(scores,key=lambda key:(-scores[key],key))[:20]

def fuse_rankings(base,extra):
    scores={}
    for r in (base[:20],extra[:20]):
        for n,key in enumerate(r,1):
            scores[key]=scores.get(key,0)+1/(60+n)
    return sorted(scores,key=lambda key:(-scores[key],key))

def unique(seq):
    return list(dict.fromkeys(seq))

def run():
    tasks=[]
    for name,pin in PINS.items():
        raw=(ROOT/name).read_bytes()
        assert hashlib.sha256(raw).hexdigest()==pin
        tasks.extend((name[:3]+":"+t[0],*t[1:]) for t in json.loads(raw)["tasks"] if t[3] in SOURCES or t[1]=="absent")
    assert len(tasks)==38 and sum(t[1]=="en" for t in tasks)==33
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest=accepted_catalog_sha256(catalog)
    assert digest=="fdf796c6bb7c8870f82d45a576ff19de6cba267c4981d6e0c4d3d27b2dcc5349"
    direct={}; cones={}; ws={}; reverse={}; refs={}; witnesses=[]; results=[]
    setup=time.monotonic()
    with ExitStack() as stack:
        dbs={}
        for src in SOURCES:
            item=next(i for i in catalog.corpora if i.source_id==src)
            paths=list((Path.home()/".cache/theseus-repo-search/split-v1"/item.artifact_identity).glob("*/receipt.json"))
            assert len(paths)==1
            root=paths[0].parent
            receipt=verify_split_projection(root,root.name)
            assert receipt["artifact_identity"]==item.artifact_identity and split_projection_sha256(receipt)==item.split_projection_sha256
            db=stack.enter_context(closing(sqlite3.connect((root/"search.sqlite").as_uri()+"?mode=ro",uri=True)))
            dbs[src]=db
            ids={r["node_key"]:r["id"] for r in csv.DictReader((root/"nodes.csv").read_text().splitlines())}
            adj={n:set() for n in ids.values()}
            for e in csv.DictReader((root/"edges.csv").read_text().splitlines()):
                if e["relation"]=="value_dependency" and e["evidence_grade"]=="ELABORATED_VALUE_DEPENDENCY":
                    a,b=ids[e["source_key"]],ids[e["target_key"]]
                    if a!=b: adj[a].add(b)
            # Exact source-row binding only for expansion; graph may include other nodes.
            bound={}
            rev=revision_column(db)
            rows={}
            for rid,path,lo,hi,hint,sha,revision in db.execute(f"SELECT id,source_path,source_start_line,source_end_line,declaration_hint,content_sha256,{rev} FROM sources"):
                rows.setdefault((path,lo,hi),[]).append((rid,hint,sha,revision))
            for node,name,path,lo,hi in db.execute("SELECT id,name,source_path,source_start_line,source_end_line FROM nodes"):
                matches=[r for r in rows.get((path,lo,hi),[]) if r[1] in (name,node.removeprefix("lean:"))]
                if node in adj and len(matches)==1:
                    rid,hint,sha,revision=matches[0]
                    bound[node]=dict(source=src,decl=node,row=rid,sha256=sha,revision=revision)
            for node,ref in bound.items():
                key=(src,node)
                refs[key]=ref
                direct[key]=adj[node]
                cones[key]=closure(node,adj)
                reverse[key]={n for n in bound if node in adj[n]}
            ws[src]=weights({n:cones[(src,n)] for n in bound})
            witnesses.append(dict(source=src,artifact=item.artifact_identity,projection=item.split_projection_sha256,fingerprint=root.name,nodes=len(adj),value_edges=sum(map(len,adj.values())),bound=len(bound)))
        setup_seconds=time.monotonic()-setup
        start=time.monotonic()
        for tid,cohort,q,src,decl in tasks:
            gold=(src,decl) if cohort!="absent" else None
            if gold:
                assert gold in refs
            fed=federate_search(tuple((s,partial(search_connection,db,q,limit=20,mode="discovery")) for s,db in dbs.items()),(),catalog_sha256=digest,limit=100,coverage_query=q)
            assert fed.searched_corpora==5 and not fed.unavailable_corpora
            base=unique((h.source_id,h.hit.declaration_id or h.hit.source_row_id) for h in fed.hits)[:20]
            seeds=[key for key in base[:5] if key in refs]
            ranks={"coverage":base}
            extras={}
            for arm in ARMS:
                if arm=="reverse":
                    counts=Counter()
                    for rank,key in enumerate(seeds,1):
                        for neighbor in reverse[key]:
                            counts[(key[0],neighbor)]+=1/rank
                    extra=sorted(counts,key=lambda k:(-counts[k],k))[:20]
                else:
                    extra=graph_rank(seeds,direct if arm=="direct" else cones,arm,ws)
                extras[arm]=extra
                ranks[arm]=fuse_rankings(base,extra)
            # Independently validate all added top10 graph identities with real exact retrieval.
            for key in set(k for ranking in ranks.values() for k in ranking[:10])-set(base):
                hit=search_connection(dbs[key[0]],key[1],mode="evidence",limit=1)
                assert len(hit)==1 and hit[0].declaration_id==key[1] and hit[0].source_row_id==refs[key]["row"]
                assert hashlib.sha256(hit[0].text.encode()).hexdigest()==refs[key]["sha256"]
            results.append(dict(task=tid,cohort=cohort,query=q,gold=gold,seeds=seeds,
                  ranks={a:{"rank":r.index(gold)+1 if gold in r else None,"top10":r[:10],
                             "new_top10":len(set(r[:10])-set(base))} for a,r in ranks.items()},
                  graph_candidates={a:len(r) for a,r in extras.items()}))
        seconds=time.monotonic()-start
        for w in witnesses:
            item=next(i for i in catalog.corpora if i.source_id==w["source"])
            root=Path.home()/".cache/theseus-repo-search/split-v1"/item.artifact_identity/w["fingerprint"]
            assert split_projection_sha256(verify_split_projection(root,root.name))==w["projection"]
    totals={}
    known=[r for r in results if r["cohort"]=="en"]
    for a in ("coverage",*ARMS):
        ranks=[r["ranks"][a]["rank"] for r in known]
        totals[a]={"hits":{str(k):sum(x is not None and x<=k for x in ranks) for k in (1,5,10)},
                   "mrr10":sum(1/x for x in ranks if x is not None and x<=10)/len(ranks),
                   "gained10":[r["task"] for r in known if (r["ranks"][a]["rank"] or 999)<=10<(r["ranks"]["coverage"]["rank"] or 999)],
                   "lost10":[r["task"] for r in known if (r["ranks"]["coverage"]["rank"] or 999)<=10<(r["ranks"][a]["rank"] or 999)],
                   "absent_with_results":sum(bool(r["ranks"][a]["top10"]) for r in results if r["cohort"]=="absent")}
    return dict(status="PASS",catalog=digest,source_revision="ce298b29d9b6c06a2a279eb8788b6e4a1a55d096",pins=PINS,witnesses=witnesses,setup_seconds=setup_seconds,evaluation_seconds=seconds,totals=totals,results=results,source_unchanged=True)

if __name__=="__main__":
    import sys
    result=run()
    Path(sys.argv[1]).write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k!="results"},ensure_ascii=False))
