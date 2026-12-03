"""Frozen new-target transfer test, with equal-display and additive retrieval."""
import csv
import hashlib
import json
import sqlite3
import time
from collections import Counter
from contextlib import ExitStack, closing
from functools import partial
from pathlib import Path

from dominator_retrieval import dominator_pairs, removal_oracle
from structural_retrieval import ROOT, SOURCES, closure, graph_rank, weights, revision_column, unique
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.multicorpus import federate_search

EXTRA_SOURCES = ("mathlib-order", "openai-edit-distance")
ALL_SOURCES = SOURCES + EXTRA_SOURCES
PANEL_SHA = "b38e4ab2a8708526197d023bcd27428b998b3dd5c3391c30d1a74dba5ec08c16"
ARMS = ("direct", "closure", "containment", "idf", "dominator")


def append_novel(base, extra, size):
    result = list(dict.fromkeys(base))
    seen = set(result)
    added = 0
    for key in extra:
        if key not in seen:
            if added >= size:
                break
            result.append(key)
            seen.add(key)
            added += 1
    return result


def page_with_backfill(base, extra, prefix, count):
    selected = append_novel(base[:prefix], extra, count)
    return append_novel(selected, base[prefix:], max(0, prefix + count - len(selected)))


def rank_of(roster, target):
    return roster.index(target) + 1 if target is not None and target in roster else None


def load_features(catalog, stack):
    dbs, direct, cones, dom, ws, refs, witnesses = {}, {}, {}, {}, {}, {}, []
    panel = json.loads((ROOT/"015-panel.json").read_text())
    earlier = "\n".join(p.read_text() for p in ROOT.glob("*panel.json") if p.name != "015-panel.json")
    for src in ALL_SOURCES:
        item = next(i for i in catalog.corpora if i.source_id == src)
        roots = list((Path.home()/".cache/theseus-repo-search/split-v1"/item.artifact_identity).glob("*/receipt.json"))
        assert len(roots) == 1
        root = roots[0].parent
        receipt = verify_split_projection(root, root.name)
        assert receipt["artifact_identity"] == item.artifact_identity
        assert split_projection_sha256(receipt) == item.split_projection_sha256
        db = stack.enter_context(closing(sqlite3.connect((root/"search.sqlite").as_uri()+"?mode=ro", uri=True)))
        dbs[src] = db
        ids = {r["node_key"]:r["id"] for r in csv.DictReader((root/"nodes.csv").read_text().splitlines())}
        adj = {n:set() for n in ids.values()}
        for edge in csv.DictReader((root/"edges.csv").read_text().splitlines()):
            if edge["relation"] == "value_dependency" and edge["evidence_grade"] == "ELABORATED_VALUE_DEPENDENCY":
                a,b = ids[edge["source_key"]],ids[edge["target_key"]]
                if a != b:
                    adj[a].add(b)
        rows = {}
        rev = revision_column(db)
        for rid,path,lo,hi,hint,sha,revision in db.execute(f"SELECT id,source_path,source_start_line,source_end_line,declaration_hint,content_sha256,{rev} FROM sources"):
            rows.setdefault((path,lo,hi),[]).append((rid,hint,sha,revision))
        bound = {}
        for node,name,path,lo,hi in db.execute("SELECT id,name,source_path,source_start_line,source_end_line FROM nodes"):
            matches = [r for r in rows.get((path,lo,hi),[]) if r[1] in (name,node.removeprefix("lean:"))]
            if node in adj and len(matches) == 1:
                bound[node] = matches[0]
        if src in EXTRA_SOURCES:
            eligible = []
            for n,row in bound.items():
                if n in earlier:
                    continue
                source = db.execute("SELECT text FROM sources WHERE id=?", (row[0],)).fetchone()[0]
                if "theorem " in source or "lemma " in source:
                    eligible.append(n)
            chosen = sorted(eligible, key=lambda n:hashlib.sha256(("014:"+n).encode()).digest())[:12]
            assert chosen == [t[2] for t in panel["tasks"] if t[1]==src], src
        checked = 0
        nonempty_checked = 0
        for n in sorted(bound, key=lambda n:hashlib.sha256(n.encode()).digest()):
            k = (src,n)
            refs[k] = bound[n]
            direct[k] = adj[n]
            cones[k] = closure(n,adj)
            dom[k] = dominator_pairs(n,adj)
            if src in EXTRA_SOURCES and (checked < 12 or (dom[k] and nonempty_checked < 6)):
                assert dom[k] == removal_oracle(n,adj)
                checked += 1
                nonempty_checked += bool(dom[k])
        ws[src] = weights({n:cones[(src,n)] for n in bound})
        witnesses.append(dict(source=src,artifact=item.artifact_identity,projection=item.split_projection_sha256,
            fingerprint=root.name,nodes=len(adj),edges=sum(map(len,adj.values())),bound=len(bound),
            nonempty=sum(bool(dom[(src,n)]) for n in bound),oracle_checks=checked))
    return dbs,direct,cones,dom,ws,refs,witnesses


def evaluate():
    raw = (ROOT/"015-panel.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == PANEL_SHA
    panel = json.loads(raw)
    tasks = panel["tasks"]
    assert len(tasks) == 26 and len({t[0] for t in tasks}) == 26
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest = accepted_catalog_sha256(catalog)
    assert digest == panel["catalog"]
    start = time.monotonic()
    with ExitStack() as stack:
        dbs,direct,cones,dom,ws,refs,witnesses = load_features(catalog,stack)
        setup_seconds = time.monotonic()-start
        start = time.monotonic()
        results = []
        for tid,src,decl,query in tasks:
            gold = (src,decl) if src else None
            if gold:
                exact = search_connection(dbs[src],decl,limit=1,mode="evidence")
                assert len(exact)==1 and exact[0].declaration_id==decl and exact[0].source_row_id==refs[gold][0]
                assert hashlib.sha256(exact[0].text.encode()).hexdigest()==refs[gold][2]
            for budget in (20,50):
                local = {s:search_connection(db,query,limit=budget,mode="discovery") for s,db in dbs.items()}
                fed = federate_search(tuple((s,partial(list,hits)) for s,hits in local.items()),(),
                    catalog_sha256=digest,limit=budget*len(dbs),coverage_query=query)
                assert fed.searched_corpora==7 and not fed.unavailable_corpora
                base=unique((h.source_id,h.hit.declaration_id or h.hit.source_row_id) for h in fed.hits)
                seeds=[k for k in base[:5] if k in refs]
                ranks={"lexical":base[:30]}
                extended={"lexical":base}
                extras={}
                for arm in ARMS:
                    feature=direct if arm=="direct" else dom if arm=="dominator" else cones
                    extra=graph_rank(seeds,feature,"closure" if arm=="dominator" else arm,ws)
                    extras[arm]=extra
                    ranks[arm]=page_with_backfill(base,extra,20,10)
                    extended[arm]=append_novel(base,extra,10)
                    assert ranks[arm][:20]==base[:20]
                    assert len(ranks[arm])>=len(ranks["lexical"])
                    assert len(ranks[arm])<=30
                    assert extended[arm][:len(base)]==base
                added=set(k for r in (*ranks.values(),*extended.values()) for k in r)-set(base)
                for key in added:
                    hit=search_connection(dbs[key[0]],key[1],mode="evidence",limit=1)
                    assert len(hit)==1 and hit[0].declaration_id==key[1] and hit[0].source_row_id==refs[key][0]
                    assert hashlib.sha256(hit[0].text.encode()).hexdigest()==refs[key][2]
                results.append(dict(task=tid,source=src,gold=gold,budget=budget,query=query,seeds=seeds,
                    nonempty_dominator_seeds=sum(bool(dom[k]) for k in seeds),
                    base=base,extras=extras,
                    pages={a:{"rank":rank_of(v,gold),"slots":len(v)} for a,v in ranks.items()},
                    full={a:{"rank":rank_of(v,gold),"slots":len(v)} for a,v in extended.items()},
                    exact_added_verified=len(added)))
        evaluation_seconds=time.monotonic()-start
        for w in witnesses:
            root=Path.home()/".cache/theseus-repo-search/split-v1"/w["artifact"]/w["fingerprint"]
            assert split_projection_sha256(verify_split_projection(root,root.name))==w["projection"]
    summary={}
    for budget in (20,50):
        known=[r for r in results if r["budget"]==budget and r["gold"]]
        summary[str(budget)]={}
        for view in ("pages","full"):
            summary[str(budget)][view]={}
            for arm in ("lexical",*ARMS):
                summary[str(budget)][view][arm]=dict(
                    hits=sum(r[view][arm]["rank"] is not None for r in known),
                    slots=sum(r[view][arm]["slots"] for r in known),
                    gained=[r["task"] for r in known if r[view][arm]["rank"] and not r[view]["lexical"]["rank"]],
                    lost=[r["task"] for r in known if not r[view][arm]["rank"] and r[view]["lexical"]["rank"]],
                    by_source={s:sum(r["source"]==s and r[view][arm]["rank"] is not None for r in known) for s in EXTRA_SOURCES})
    return dict(status="PASS",catalog=digest,panel_sha256=PANEL_SHA,production_revision="ce298b29d9b6c06a2a279eb8788b6e4a1a55d096",
        witnesses=witnesses,summary=summary,setup_seconds=setup_seconds,evaluation_seconds=evaluation_seconds,results=results)

if __name__=="__main__":
    import sys
    d=evaluate()
    Path(sys.argv[1]).write_text(json.dumps(d,indent=2,ensure_ascii=False)+"\n")
    print(json.dumps({k:v for k,v in d.items() if k not in ("results","witnesses")},ensure_ascii=False))
