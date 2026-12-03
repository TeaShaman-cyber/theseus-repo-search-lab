import json
import sqlite3
from pathlib import Path
from collections import defaultdict
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.projection import read_projection_provenance

ROOT=Path.home()/".cache/theseus-repo-search/split-v1"
totals=defaultdict(int)
catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
assert accepted_catalog_sha256(catalog)=="fdf796c6bb7c8870f82d45a576ff19de6cba267c4981d6e0c4d3d27b2dcc5349"
sources=("fixing-the-fixpoint","nikolaou-proof-space","mathlib-order","openai-long-gaps","decreasing-diagrams-complete","theseus-digamma","openai-edit-distance","provenance-lean")
for source in sources:
    item=next(i for i in catalog.corpora if i.source_id==source)
    receipts=list((ROOT/item.artifact_identity).glob("*/receipt.json"))
    assert len(receipts)==1
    root=receipts[0].parent
    receipt=verify_split_projection(root,root.name)
    assert receipt["artifact_identity"]==item.artifact_identity
    assert split_projection_sha256(receipt)==item.split_projection_sha256
    p=root/"search.sqlite"
    with sqlite3.connect(p.as_uri()+"?mode=ro",uri=True) as db:
        prov=read_projection_provenance(db)
        allow=prov.source_binding_policy is not None
        for query in ("map bound","kernel derivative","fixed point","sum product"):
            hits=search_connection(db,query,limit=20)
            hints=sorted({h.declaration_hint for h in hits if h.declaration_hint is not None and h.match_mode!="exact"})
            if not hints: continue
            def measured(fn):
                calls=0
                def step():
                    nonlocal calls
                    calls+=1
                    return 0
                db.set_progress_handler(step,100)
                try: result=fn()
                finally: db.set_progress_handler(None,0)
                return result,calls
            def original():
                return {h:db.execute("SELECT id,source_path,source_start_line,source_end_line FROM nodes WHERE name = ? OR (? AND id = ?) ORDER BY id",(h,int(allow),"lean:"+h)).fetchall() for h in hints}
            def batched():
                placeholders=",".join("?" for _ in hints)
                sql="SELECT id,name,source_path,source_start_line,source_end_line FROM nodes WHERE name IN ("+placeholders+")"
                args=tuple(hints)
                if allow:
                    sql+=" OR id IN ("+placeholders+")"
                    args+=tuple("lean:"+h for h in hints)
                sql+=" ORDER BY id"
                grouped={h:[] for h in hints}
                for nid,name,path,lo,hi in db.execute(sql,args):
                    keys={name}
                    if allow and nid.startswith("lean:"):
                        keys.add(nid[5:])
                    for h in keys.intersection(grouped):
                        grouped[h].append((nid,path,lo,hi))
                return grouped
            expected,old=measured(original)
            actual,new=measured(batched)
            assert expected==actual,(p,query)
            totals["cases"]+=1
            totals["hints"]+=len(hints)
            totals["original_sql"]+=len(hints)
            totals["batched_sql"]+=1
            totals["original_vm_step_samples"]+=old
            totals["batched_vm_step_samples"]+=new
        totals["projections"]+=1
print(json.dumps(dict(totals)))
