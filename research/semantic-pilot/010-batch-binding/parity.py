import hashlib
import importlib.util
import json
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.retrieval import search_connection

old_path = Path(sys.argv[1])
assert hashlib.sha256(old_path.read_bytes()).hexdigest() == "3529baec7c59f11b332fd448f709039db9fd7632906b0c8b6c582417464be8b7"
spec = importlib.util.spec_from_file_location("theseus_repo_search.old_retrieval", old_path)
old = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = old
spec.loader.exec_module(old)
catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
assert accepted_catalog_sha256(catalog) == "fdf796c6bb7c8870f82d45a576ff19de6cba267c4981d6e0c4d3d27b2dcc5349"
sources = ("fixing-the-fixpoint","nikolaou-proof-space","mathlib-order","openai-long-gaps","decreasing-diagrams-complete","theseus-digamma","openai-edit-distance","provenance-lean")
cache = Path.home()/".cache/theseus-repo-search/split-v1"
totals = dict(projections=0,cases=0,hits=0,exact=0,unbound=0,empty=0,old_sql=0,new_sql=0)
witnesses=[]
for source in sources:
    item=next(i for i in catalog.corpora if i.source_id==source)
    roots=list((cache/item.artifact_identity).glob("*/receipt.json"))
    assert len(roots)==1
    root=roots[0].parent
    receipt=verify_split_projection(root,root.name)
    assert receipt["artifact_identity"]==item.artifact_identity and split_projection_sha256(receipt)==item.split_projection_sha256
    with sqlite3.connect((root/"search.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        exact=db.execute("SELECT id FROM nodes ORDER BY id LIMIT 2").fetchall()
        cases=[(q,mode,k) for q in ("map bound","kernel derivative","fixed point","sum product","zxq_307_absent") for mode in ("discovery","evidence") for k in (5,20,50,101)]
        cases += [(q[0],mode,20) for q in exact for mode in ("discovery","evidence")]
        for query,mode,k in cases:
            calls=[]
            db.set_trace_callback(calls.append)
            a=[asdict(x) for x in old.search_connection(db,query,mode=mode,limit=k)]
            totals["old_sql"]+=len(calls)
            calls.clear()
            b=[asdict(x) for x in search_connection(db,query,mode=mode,limit=k)]
            totals["new_sql"]+=len(calls)
            db.set_trace_callback(None)
            assert a==b,(source,query,mode,k)
            totals["cases"]+=1
            totals["hits"]+=len(b)
            totals["exact"]+=sum(x["match_mode"]=="exact" for x in b)
            totals["unbound"]+=sum(x["declaration_id"] is None for x in b)
            totals["empty"]+=not b
    totals["projections"]+=1
    witnesses.append({"source":source,"artifact":item.artifact_identity,"projection":item.split_projection_sha256})
print(json.dumps({"status":"PASS","old_source_sha256":hashlib.sha256(old_path.read_bytes()).hexdigest(),"totals":totals,"witnesses":witnesses}))
