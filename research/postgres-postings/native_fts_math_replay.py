"""Local read-only diagnostic on accepted public sources; SQLite proxy, not pg_fts."""
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from native_fts_math import math_tokens, project_document
from native_fts_relevance import capture_rows

PAIRS = (("a ≤ b","a ≥ b"),("a = b","a ≠ b"),("∀ x, P x","∃ x, P x"),
         ("P → Q","P ↔ Q"),("x + y","x - y"),("PD.Gauss.I","PD.Gauss.I'"))


def query(db, text, *, symbolic, phrase):
    tokens = math_tokens(text) if symbolic else re.findall(r"\w+",text)
    if not tokens:
        return []
    expression = '"'+" ".join(tokens)+'"' if phrase else " AND ".join('"'+t+'"' for t in tokens)
    return [r[0] for r in db.execute(
        "SELECT rowid FROM docs WHERE docs MATCH ? ORDER BY rank,rowid",(expression,))]


def build(db, rows, *, symbolic):
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(hint,body,content='',tokenize='unicode61')")
    before = db.execute("PRAGMA page_count").fetchone()[0]
    t = time.monotonic()
    db.executemany("INSERT INTO docs(rowid,hint,body) VALUES(?,?,?)",
                   ((i,"",project_document(h,b)) if symbolic else (i,h,b)
                    for i,(h,b) in enumerate(rows,1)))
    db.commit()
    db.execute("INSERT INTO docs(docs) VALUES('optimize')")
    db.commit()
    return {"build_s":time.monotonic()-t,
            "pages":db.execute("PRAGMA page_count").fetchone()[0]-before,
            "page_bytes":db.execute("PRAGMA page_size").fetchone()[0]}


def literal_pattern(expression):
    return re.compile(r"(?<![\w'′])"+re.escape(expression)+r"(?![\w'′])")


def literal_ids(rows, expression):
    # Independent raw-string witness; case-sensitive and exact spacing.
    # This is not a complete oracle for whitespace/token-normalized phrases.
    pattern = literal_pattern(expression)
    return {i for i,(h,b) in enumerate(rows,1) if pattern.search(h) or pattern.search(b)}


def install_literal_sources(db, rows):
    db.execute("CREATE TABLE raw_sources(doc INTEGER PRIMARY KEY,hint TEXT,body TEXT)")
    db.executemany("INSERT INTO raw_sources VALUES(?,?,?)",
                   ((i,h,b) for i,(h,b) in enumerate(rows,1)))
    db.create_function("literal_match",2,
                       lambda text,expression: bool(literal_pattern(expression).search(text)),
                       deterministic=True)


def literal_search(db, expression, limit):
    terms = re.findall(r"\w+",expression)
    if not terms:
        raise ValueError("literal probe requires at least one lexical term")
    match = " AND ".join('"'+term+'"' for term in terms)
    return [r[0] for r in db.execute(
        """SELECT docs.rowid FROM docs JOIN raw_sources s ON s.doc=docs.rowid
           WHERE docs MATCH ? AND (literal_match(s.hint,?) OR literal_match(s.body,?))
           ORDER BY docs.rank,docs.rowid LIMIT ?""",(match,expression,expression,limit))]


def run(root, cache, out):
    from theseus_repo_search.accepted_catalog import load_accepted_catalog
    from theseus_repo_search.split_projection import (
        split_projection_sha256,
        verify_split_projection,
    )

    spec = json.loads((root/"research/postgres-postings/native_fts_relevance_panel.json").read_text())
    catalog = load_accepted_catalog(root/"producer/accepted-corpora.json")
    items = {x.source_id:x for x in catalog.corpora}
    paths: dict[str,Path] = {}
    for panel in spec["panels"]:
        for w in panel["witnesses"]:
            source = w["source"]
            if source in paths:
                continue
            item = items[source]
            directory = cache/"split-v1"/w["artifact"]/w["fingerprint"]
            receipt = verify_split_projection(directory,w["fingerprint"])
            if (receipt["artifact_identity"] != item.artifact_identity
                    or split_projection_sha256(receipt) != item.split_projection_sha256):
                raise ValueError("accepted split differs")
            paths[source] = directory/"search.sqlite"

    panel_reports: list[dict[str, object]] = []
    formal_reports: list[dict[str, object]] = []
    report: dict[str, object] = {
        "scope":"SQLite contentless proxy; not native PG performance",
        "panels":panel_reports,"formal":formal_reports,
    }
    for panel in spec["panels"]:
        rows,gold,_ = capture_rows(panel,paths)
        fields = [(r["hint"],r["body"]) for r in rows]
        arms: dict[str, object] = {}
        result = {"panel":panel["name"],"rows":len(rows),"arms":arms}
        for symbolic in (False,True):
            with closing(sqlite3.connect(":memory:")) as db:
                inventory = build(db,fields,symbolic=symbolic)
                ranks = {}
                for task in panel["tasks"]:
                    tokens = math_tokens(task["query"]) if symbolic else re.findall(r"\w+",task["query"])
                    expression = " OR ".join('"'+t+'"' for t in tokens)
                    ids = [r[0] for r in db.execute(
                        "SELECT rowid FROM docs WHERE docs MATCH ? ORDER BY rank,rowid LIMIT 10",(expression,))]
                    g = gold.get(task["id"])
                    ranks[task["id"]] = ids.index(g)+1 if g in ids else None
                en = [ranks[t["id"]] for t in panel["tasks"] if t["cohort"]=="en"]
                arms["symbolic" if symbolic else "old"] = {
                    **inventory,"hit5":sum(r is not None and r<=5 for r in en),
                    "hit10":sum(r is not None and r<=10 for r in en),"ranks":ranks}
        panel_reports.append(result)
    with closing(sqlite3.connect(paths["mathlib-order"].as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        source_rows = db.execute("SELECT id,declaration_hint,text,content_sha256 FROM sources ORDER BY id").fetchall()
    if any(hashlib.sha256(b.encode("utf-8")).hexdigest()!=digest for _,_,b,digest in source_rows):
        raise ValueError("source text digest mismatch")
    fields = [(h or "",b) for _,h,b,_ in source_rows]
    report["mathlib_source_roster_sha256"] = hashlib.sha256(
        json.dumps([(rid,digest) for rid,_,_,digest in source_rows],ensure_ascii=False).encode()
    ).hexdigest()
    report["mathlib_rows"] = len(fields)
    with closing(sqlite3.connect(":memory:")) as old, closing(sqlite3.connect(":memory:")) as new:
        report["old_index"] = build(old,fields,symbolic=False)
        report["new_index"] = build(new,fields,symbolic=True)
        install_literal_sources(old,fields)
        for a,b in PAIRS[:-1]:
            entry: dict[str, object] = {"pair":[a,b]}
            for symbolic,db in ((False,old),(True,new)):
                arm = "symbolic" if symbolic else "old"
                aa,bb = (set(query(db,t,symbolic=symbolic,phrase=symbolic)) for t in (a,b))
                raw = [literal_ids(fields,t) for t in (a,b)]
                entry[arm] = {"counts":[len(aa),len(bb)],"identical":aa==bb,
                              "intersection":len(aa&bb),"literal_counts":[len(x) for x in raw],
                              "literal_missing":[len(x-y) for x,y in zip(raw,(aa,bb),strict=True)],
                              "extra_vs_literal":[len(y-x) for x,y in zip(raw,(aa,bb),strict=True)]}
            comparisons = []
            for expression in (a,b):
                raw = literal_ids(fields,expression)
                old_and = query(old,expression,symbolic=False,phrase=False)
                old_phrase = query(old,expression,symbolic=False,phrase=True)
                new_and = query(new,expression,symbolic=True,phrase=False)
                new_phrase = query(new,expression,symbolic=True,phrase=True)
                t = time.monotonic()
                filtered = literal_search(old,expression,5)
                filter_ms = (time.monotonic()-t)*1000
                expected = [i for i in old_and if i in raw][:5]
                if filtered != expected:
                    raise ValueError("pre-limit literal filter witness differs")
                comparisons.append({"expression":expression,
                    "pre_limit_filter_ms":filter_ms,
                    "pre_limit_filter_count":len(filtered),
                    "counts":{"old_and":len(old_and),"old_phrase":len(old_phrase),
                              "new_and":len(new_and),"new_phrase":len(new_phrase)},
                    "raw_count":len(raw),
                    "raw_in_old_top20":len(raw.intersection(old_and[:20])),
                    "raw_in_old_top50":len(raw.intersection(old_and[:50])),
                    "raw_missing_old_full":len(raw.difference(old_and)),
                    "raw_missing_new_phrase":len(raw.difference(new_phrase)),
                    "first5_raw_filter":[source_rows[i-1][0] for i in old_and if i in raw][:5]})
            entry["matched_controls"] = comparisons
            formal_reports.append(entry)
    report["panel_sha256"] = hashlib.sha256((root/"research/postgres-postings/native_fts_relevance_panel.json").read_bytes()).hexdigest()
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(report,ensure_ascii=False),flush=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--cache",type=Path,default=Path.home()/".cache/theseus-repo-search")
    args = parser.parse_args()
    run(Path(__file__).resolve().parents[2],args.cache,args.out)
