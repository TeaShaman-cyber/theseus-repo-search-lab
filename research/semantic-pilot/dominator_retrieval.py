"""013: exploratory structural retrieval with proper internal dominators."""
import csv
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from collections import Counter
from contextlib import ExitStack, closing

from structural_retrieval import (
    ROOT, SOURCES, closure, graph_rank, weights, revision_column,
)
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection


def dominator_pairs(root, adj):
    # Reverse postorder on the reachable graph; iterative immediate dominators.
    seen = {root}
    post = []
    stack = [(root, iter(adj.get(root, ())))]
    while stack:
        node, children = stack[-1]
        child = next(children, None)
        if child is None:
            post.append(node)
            stack.pop()
        elif child not in seen:
            seen.add(child)
            stack.append((child, iter(adj.get(child, ()))))
    order = post[::-1]
    position = {node: i for i, node in enumerate(order)}
    incoming = {node: [] for node in order}
    for node in order:
        for child in adj.get(node, ()):
            incoming[child].append(node)
    parent = {root: root}

    def intersect(a, b):
        while a != b:
            while position[a] > position[b]:
                a = parent[a]
            while position[b] > position[a]:
                b = parent[b]
        return a

    changed = True
    while changed:
        changed = False
        for node in order[1:]:
            predecessors = [p for p in incoming[node] if p in parent]
            if not predecessors:
                continue
            candidate = predecessors[0]
            for p in predecessors[1:]:
                candidate = intersect(candidate, p)
            if parent.get(node) != candidate:
                parent[node] = candidate
                changed = True
    assert len(parent) == len(order)
    pairs = set()
    for target in order[1:]:
        p = parent[target]
        while p != root:
            pairs.add((target, p))
            p = parent[p]
    return pairs


def removal_oracle(root, adj):
    reachable = closure(root, adj)
    pairs = set()
    for d in reachable:
        seen = {root, d}
        todo = [root]
        while todo:
            for n in adj.get(todo.pop(), ()):
                if n not in seen:
                    seen.add(n)
                    todo.append(n)
        pairs.update((t, d) for t in reachable - seen)
    return pairs


def separate_page(base, extra, size=10):
    page = list(dict.fromkeys(base))[:size]
    seen = set(page)
    related = []
    for key in extra:
        if key not in seen:
            seen.add(key)
            related.append(key)
            if len(related) == size:
                break
    return page + related


def run():
    old = json.loads((ROOT/"011-structural-receipt.json").read_text())
    pages = json.loads((ROOT/"012-paging-receipt.json").read_text())
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest = accepted_catalog_sha256(catalog)
    assert digest == old["catalog"] == pages["catalog"]
    assert old["pins"] == pages["pins"]
    assert len(old["results"]) == len(pages["results"]) == 38
    direct, cones, dom, ws, refs, witnesses = {}, {}, {}, {}, {}, []
    start = time.monotonic()
    with ExitStack() as stack:
        dbs = {}
        for src in SOURCES:
            item = next(i for i in catalog.corpora if i.source_id == src)
            roots = list((Path.home()/".cache/theseus-repo-search/split-v1"/item.artifact_identity).glob("*/receipt.json"))
            assert len(roots) == 1
            root = roots[0].parent
            receipt = verify_split_projection(root, root.name)
            assert receipt["artifact_identity"] == item.artifact_identity and split_projection_sha256(receipt) == item.split_projection_sha256
            db = stack.enter_context(closing(sqlite3.connect((root/"search.sqlite").as_uri()+"?mode=ro", uri=True)))
            dbs[src] = db
            ids = {r["node_key"]:r["id"] for r in csv.DictReader((root/"nodes.csv").read_text().splitlines())}
            adj = {n:set() for n in ids.values()}
            for e in csv.DictReader((root/"edges.csv").read_text().splitlines()):
                if e["relation"] == "value_dependency" and e["evidence_grade"] == "ELABORATED_VALUE_DEPENDENCY":
                    a,b = ids[e["source_key"]],ids[e["target_key"]]
                    if a != b:
                        adj[a].add(b)
            rows = {}
            rev = revision_column(db)
            for rid,path,lo,hi,hint,sha,revision in db.execute(f"SELECT id,source_path,source_start_line,source_end_line,declaration_hint,content_sha256,{rev} FROM sources"):
                rows.setdefault((path,lo,hi),[]).append((rid,hint,sha,revision))
            bound = {}
            for node,name,path,lo,hi in db.execute("SELECT id,name,source_path,source_start_line,source_end_line FROM nodes"):
                matches = [r for r in rows.get((path,lo,hi),[]) if r[1] in (name,node.removeprefix("lean:"))]
                if node in adj and len(matches)==1:
                    bound[node] = matches[0]
            # Deterministic independent deletion checks on first 12 roots, and
            # six nonempty profiles when available (root selection not task-based).
            checked = 0
            nonempty_checked = 0
            for node in sorted(bound, key=lambda n:hashlib.sha256(n.encode()).digest()):
                key = (src,node)
                refs[key] = bound[node]
                direct[key] = adj[node]
                cones[key] = closure(node,adj)
                dom[key] = dominator_pairs(node,adj)
                if checked < 12 or (dom[key] and nonempty_checked < 6):
                    assert dom[key] == removal_oracle(node,adj), key
                    checked += 1
                    nonempty_checked += bool(dom[key])
            ws[src] = weights({n:cones[(src,n)] for n in bound})
            witnesses.append(dict(source=src,artifact=item.artifact_identity,projection=item.split_projection_sha256,
                fingerprint=root.name,bound=len(bound),nonempty=sum(bool(dom[(src,n)]) for n in bound),
                pair_count=sum(len(dom[(src,n)]) for n in bound),oracle_checks=checked,nonempty_oracle_checks=nonempty_checked))
        setup = time.monotonic()-start
        results = []
        prior = {r["task"]:r for r in old["results"]}
        arms = ("direct","closure","containment","idf","dominator")
        start = time.monotonic()
        for row in pages["results"]:
            r=prior[row["task"]]
            assert r["gold"]==row["gold"]
            gold=tuple(r["gold"]) if r["gold"] else None
            base=[tuple(k) for k in row["arms"]["20"]["full_roster"]]
            assert base[:10]==[tuple(k) for k in r["ranks"]["coverage"]["top10"]]
            seeds=[tuple(k) for k in r["seeds"]]
            assert seeds==[k for k in base[:5] if k in refs]
            ranks={"lexical":base[:20]}
            extras={}
            for arm in arms:
                features=direct if arm=="direct" else dom if arm=="dominator" else cones
                extra=graph_rank(seeds,features,"closure" if arm=="dominator" else arm,ws)
                extras[arm]=extra
                ranks[arm]=separate_page(base,extra)
            for key in set(k for ranking in ranks.values() for k in ranking)-set(base[:20]):
                hit=search_connection(dbs[key[0]],key[1],mode="evidence",limit=1)
                assert len(hit)==1 and hit[0].declaration_id==key[1] and hit[0].source_row_id==refs[key][0]
                assert hashlib.sha256(hit[0].text.encode()).hexdigest()==refs[key][2]
            results.append(dict(task=r["task"],cohort=r["cohort"],gold=gold,seeds=seeds,
                ranks={a:{"rank":v.index(gold)+1 if gold in v else None,"roster":v} for a,v in ranks.items()},
                graph_candidates={a:len(v) for a,v in extras.items()},
                nonempty_dominator_seeds=sum(bool(dom[k]) for k in seeds)))
        elapsed=time.monotonic()-start
        for w in witnesses:
            root=Path.home()/".cache/theseus-repo-search/split-v1"/w["artifact"]/w["fingerprint"]
            assert split_projection_sha256(verify_split_projection(root,root.name))==w["projection"]
    known=[r for r in results if r["cohort"]=="en"]
    totals={}
    for a in ("lexical",*arms):
        totals[a]=dict(hits20=sum(r["ranks"][a]["rank"] is not None for r in known),
            gained=[r["task"] for r in known if r["ranks"][a]["rank"] and not r["ranks"]["lexical"]["rank"]],
            lost=[r["task"] for r in known if not r["ranks"][a]["rank"] and r["ranks"]["lexical"]["rank"]],
            slots=sum(len(r["ranks"][a]["roster"]) for r in known))
    return dict(status="PASS",catalog=digest,pins=old["pins"],witnesses=witnesses,summary=totals,
        known=len(known),nonempty_seed_queries=sum(bool(r["nonempty_dominator_seeds"]) for r in known),
        setup_seconds=setup,evaluation_seconds=elapsed,results=results)

if __name__=="__main__":
    import sys
    d=run()
    Path(sys.argv[1]).write_text(json.dumps(d,indent=2,ensure_ascii=False)+"\n")
    print(json.dumps({k:v for k,v in d.items() if k!="results"},ensure_ascii=False))
