"""Compare explicit query formulations on a pinned development task panel."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from module_discovery import default_cache, discover_cached, tokens

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256, load_accepted_catalog
from theseus_repo_search.retrieval import search_connection

ROOT = Path(__file__).resolve().parent


def formal_query(vocabulary, source_id, query):
    """Match only complete, explicit source-conditioned alias/facet phrases."""
    if source_id != vocabulary["source_id"]:
        return None
    words = tokens(query)
    matches = {
        facet["query"]
        for alias in vocabulary["aliases"]
        for facet in vocabulary["facets"]
        if words == tokens(alias) + tokens(facet["phrase"])
    }
    return next(iter(matches)) if len(matches) == 1 else None


def witness_rank(hits, gold, *, source_id=None):
    if not gold:
        raise ValueError("unjudged task has no witness rank")
    return next((rank for rank, hit in enumerate(hits, 1)
                 if (source_id is None or hit.get("source_id") == source_id)
                 and hit["declaration_id"] in gold and hit["source_row_id"]
                 and hit["source_path"] and hit["text_sha256"]), None)


def run_search(conn, query, mode, gold):
    hits = search_connection(conn, query, mode=mode, limit=5)
    rows = [{"declaration_id": h.declaration_id, "source_row_id": h.source_row_id,
             "source_path": h.source_path, "source_start_line": h.source_start_line,
             "source_end_line": h.source_end_line, "source_revision": h.source_revision,
             "match_mode": h.match_mode, "text_sha256": sha256(h.text.encode()).hexdigest() if h.text else None}
            for h in hits]
    return {"query": query, "mode": mode, "hits": rows, "rank": witness_rank(rows, gold)}


def main():
    panel = json.loads((ROOT / "panel.json").read_text())
    vocabulary = json.loads((ROOT / "vocabulary.json").read_text())
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest = accepted_catalog_sha256(catalog)
    if panel["catalog_sha256"] != digest:
        raise ValueError("panel catalog differs")
    rows = []
    skipped = []
    for task in panel["tasks"]:
        if task["gold_status"] != "KNOWN_WITNESS":
            skipped.append(task["id"])
            continue
        item = next(i for i in catalog.corpora if i.source_id == task["source"])
        meta = discover_cached(item, default_cache(), digest, "edit distance")
        if meta["status"] == "UNAVAILABLE":
            raise RuntimeError(f"unavailable replay input: {item.source_id}")
        if meta["source_revision"] != vocabulary["source_revision"]:
            raise ValueError("vocabulary source revision differs")
        db = (default_cache() / "split-v1" / item.artifact_identity
              / meta["full_projection_fingerprint"] / "search.sqlite")
        normalized = " ".join(tokens(task["query"]))
        forms = {"original": task["query"], "normalized": normalized,
                 "natural_reformulation": task["reformulation"]}
        methods = [(f"{label}_{mode}", query, mode)
                   for label, query in forms.items() for mode in ("evidence", "discovery")]
        formal = formal_query(vocabulary, item.source_id, task["query"])
        if formal is not None:
            methods.append(("controlled_evidence", formal, "evidence"))
        methods.append(("known_id_ceiling", task["gold"][0], "evidence"))
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            results = {label: run_search(conn, query, mode, task["gold"])
                       for label, query, mode in methods}
        rows.append({"task": task["id"], "source_id": item.source_id,
                     "artifact_identity": item.artifact_identity,
                     "split_projection_sha256": item.split_projection_sha256,
                     "full_projection_fingerprint": meta["full_projection_fingerprint"],
                     "gold": task["gold"], "methods": results})
    totals = {}
    for method in sorted({k for row in rows for k in row["methods"]}):
        ranks = [row["methods"].get(method, {}).get("rank") for row in rows]
        totals[method] = {"hit_at_5": sum(r is not None for r in ranks),
                          "judged_tasks": len(rows),
                          "mrr_at_5": round(sum(1/r for r in ranks if r is not None) / len(rows), 6)}
    print(json.dumps({"schema": "theseus.task-relevance-replay.v1", "catalog_sha256": digest,
                      "scope": "one verified split, development labels only",
                      "tasks": rows, "unjudged_not_scored": skipped, "totals": totals},
                     indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
