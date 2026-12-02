"""Research-only matched-pool lexical / pinned USER2 comparison."""
import argparse
import hashlib
import json
import re
import resource
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256, load_accepted_catalog
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256

ROOT = Path(__file__).resolve().parent


def lexical(db, query, operator):
    terms = re.findall(r"\w+", query)
    if not terms:
        return []
    expression = (" " + operator + " ").join(f'"{term}"' for term in terms)
    return [row[0]-1 for row in db.execute(
        "SELECT rowid FROM docs WHERE docs MATCH ? ORDER BY bm25(docs), rowid LIMIT 20",
        (expression,))]


def fuse(left, right):
    totals = {}
    for ranking in (left[:20], right[:20]):
        for rank, index in enumerate(ranking, 1):
            totals[index] = totals.get(index, 0) + 1/(60+rank)
    return sorted(totals, key=lambda i: (-totals[i], i))


def score(ranking, gold):
    return next((rank for rank, i in enumerate(ranking, 1) if i == gold), None)


def capture(panel, cache):
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    if accepted_catalog_sha256(catalog) != panel["catalog"]:
        raise ValueError("catalog mismatch")
    rows, gold, witnesses = [], {}, []
    for source, path in panel["scope"].items():
        item = next(i for i in catalog.corpora if i.source_id == source)
        receipts = sorted((cache/"split-v1"/item.artifact_identity).glob("*/receipt.json"))
        if len(receipts) != 1:
            raise ValueError("unique projection required: "+source)
        root = receipts[0].parent
        receipt = verify_split_projection(root, root.name)
        if receipt["artifact_identity"] != item.artifact_identity or split_projection_sha256(receipt) != item.split_projection_sha256:
            raise ValueError("accepted projection mismatch: "+source)
        with closing(sqlite3.connect((root/"search.sqlite").as_uri()+"?mode=ro", uri=True)) as conn:
            start = len(rows)
            for rid, rev, hint, body, digest in conn.execute(
                "SELECT id,source_commit,declaration_hint,text,content_sha256 FROM sources WHERE source_path=? ORDER BY id", (path,)):
                if hashlib.sha256(body.encode()).hexdigest() != digest:
                    raise ValueError("source digest mismatch")
                rows.append(dict(source=source,path=path,id=rid,revision=rev,hint=hint or "",text=body,sha256=digest))
            lookup = {r["id"]:i for i,r in enumerate(rows[start:],start)}
            for tid, cohort, query, src, declaration in panel["tasks"]:
                if src != source:
                    continue
                hits = search_connection(conn,declaration,mode="evidence",limit=1)
                if len(hits)!=1 or hits[0].declaration_id!=declaration or hits[0].source_row_id not in lookup:
                    raise ValueError("unbound gold: "+tid)
                i = lookup[hits[0].source_row_id]
                if hits[0].text != rows[i]["text"]:
                    raise ValueError("gold content mismatch")
                gold[tid] = i
            witnesses.append(dict(source=source,artifact=item.artifact_identity,projection=item.split_projection_sha256,
                                  fingerprint=root.name,rows=len(rows)-start))
    if len(rows)!=240 or len(gold)!=16:
        raise ValueError("frozen roster mismatch")
    return rows,gold,witnesses


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",type=Path,required=True)
    parser.add_argument("--cache",type=Path,default=Path.home()/".cache/theseus-repo-search")
    parser.add_argument("--receipt",type=Path,required=True)
    a=parser.parse_args()
    panel=json.loads((ROOT/"panel.json").read_text())
    rows,gold,witnesses=capture(panel,a.cache)
    # Pinned upstream adapter; loaded from the exact Session Search revision.
    from local_user2 import User2Encoder
    import numpy as np
    texts=[r["path"]+"\n"+r["hint"]+"\n"+r["text"] for r in rows]
    db=sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(path,hint,text,tokenize='unicode61')")
    db.executemany("INSERT INTO docs VALUES(?,?,?)",[(r["path"],r["hint"],r["text"]) for r in rows])
    t=time.monotonic()
    enc=User2Encoder(a.model)
    load=time.monotonic()-t
    lengths=[len(ids) for ids in enc.tokenizer(["search_document: "+x for x in texts],truncation=False,verbose=False)["input_ids"]]
    t=time.monotonic()
    vectors=np.asarray([v for i in range(0,len(texts),8) for v in enc.encode(texts[i:i+8],query=False)],dtype=np.float32)
    doc_wall=time.monotonic()-t
    if vectors.shape!=(len(rows),384) or not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors,axis=1),1,atol=1e-5):
        raise ValueError("invalid vector roster")
    results=[]
    for tid,cohort,query,src,decl in panel["tasks"]:
        t=time.monotonic()
        strict=lexical(db,query,"AND")
        broad=lexical(db,query,"OR")
        lexical_ms=1000*(time.monotonic()-t)
        t=time.monotonic()
        q=np.asarray(enc.encode([query],query=True)[0],dtype=np.float32)
        similarities=vectors@q
        dense=sorted(range(len(rows)),key=lambda i:(-float(similarities[i]),i))[:20]
        hybrid=fuse(broad,dense)
        dense_ms=1000*(time.monotonic()-t)
        rankings={"strict":strict,"discovery":broad,"dense":dense,"rrf":hybrid}
        result=dict(task=tid,cohort=cohort,lexical_ms=round(lexical_ms,3),dense_ms=round(dense_ms,3),
                    top1_cosine=float(similarities[dense[0]]),
                    arms={name:dict(rank=score(rank,gold[tid]) if tid in gold else None,
                                    count=len(rank[:10]),
                                    payload_bytes=sum(len(rows[i]["text"].encode()) for i in rank[:10]),
                                    top10=[{k:rows[i][k] for k in ("source","id","hint","sha256")} for i in rank[:10]])
                          for name,rank in rankings.items()})
        if tid in gold:
            result["gold"]={k:rows[gold[tid]][k] for k in ("source","id","revision","sha256")}
        if cohort=="exact":
            result["exact_id_rank"]=1
        results.append(result)
    totals={}
    for cohort in ("en","ru","exact"):
        group=[r for r in results if r["cohort"]==cohort]
        totals[cohort]={}
        for name in ("strict","discovery","dense","rrf"):
            ranks=[r["arms"][name]["rank"] for r in group]
            totals[cohort][name]=dict(n=len(group),**{f"hit_at_{k}":sum(r is not None and r<=k for r in ranks) for k in (1,5,10)},
                                     mrr_at_10=round(sum(1/r for r in ranks if r is not None and r<=10)/len(group),6))
    after,after_gold,after_witnesses=capture(panel,a.cache)
    if (rows,gold,witnesses)!=(after,after_gold,after_witnesses):
        raise ValueError("source changed")
    result=dict(status="PASS",scope="four complete selected modules, known-witness development panel only",
                panel_sha256=hashlib.sha256((ROOT/"panel.json").read_bytes()).hexdigest(),witnesses=witnesses,
                rows=len(rows),model_load_s=round(load,3),document_encoding_s=round(doc_wall,3),
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                truncated=sum(n>512 for n in lengths),vector_bytes=vectors.nbytes,
                totals=totals,results=results,source_unchanged=True)
    a.receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k!="results"},ensure_ascii=False))

if __name__=="__main__":
    main()
