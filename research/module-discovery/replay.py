"""Reproduce the scoped metadata retrieval comparison on verified cached splits."""
import json
import sqlite3
import subprocess
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from module_discovery import default_cache, discover_cached, tokens

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256, load_accepted_catalog
from theseus_repo_search.retrieval import search_connection

CASES = (
    ("original_camel", "openai-edit-distance", "editDistance", None),
    ("plain_words", "openai-edit-distance", "edit distance", None),
    ("original_synonym", "openai-edit-distance", "Levenshtein", None),
    ("metric_intent", "openai-edit-distance", "editDistance", "triangle"),
    ("heldout_module", "fixing-the-fixpoint", "resourceAnalysis", None),
    ("heldout_module", "provenance-lean", "aggQueryRewriting", None),
    ("heldout_gap", "fixing-the-fixpoint", "fixed point", None),
    ("negative_scope", "fixing-the-fixpoint", "edit distance", None),
)


def baseline(conn, query):
    hits = search_connection(conn, query, mode="evidence", limit=5)
    return {"query": query, "hits": [
        {"declaration_id": h.declaration_id, "source_path": h.source_path,
         "match_mode": h.match_mode} for h in hits
    ]}


def compare(item, cache, digest, label, query, name=None):
    meta = discover_cached(item, cache, digest, query, name=name, candidate_limit=5)
    if meta["status"] == "UNAVAILABLE":
        raise RuntimeError(f"unavailable replay input: {item.source_id}")
    db = (cache / "split-v1" / item.artifact_identity
          / meta["full_projection_fingerprint"] / "search.sqlite")
    direct = query + (" " + name if name else "")
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        orig = baseline(conn, direct)
        reform = baseline(conn, " ".join(tokens(direct)))
        exact = baseline(conn, "cost_triangle") if label == "metric_intent" else None
    return {"label": label, "source_id": item.source_id, "baseline": orig,
            "normalized_baseline": reform, "known_exact_control": exact,
            "metadata": meta}


def validate_context(payload, metadata, root):
    if payload.get("status") != "FOUND" or payload.get("target_id") != root:
        raise ValueError("unexpected context result")
    for key in ("catalog_sha256", "artifact_identity", "source_revision",
                "source_id", "split_projection_sha256"):
        if payload.get(key) != metadata[key]:
            raise ValueError(f"context identity mismatch: {key}")
    if not any(e.get("source_id") == root
               and e.get("target_id") == "lean:OAI.EditDistortion.cost_spec"
               and e.get("evidence_grade") == "ELABORATED_VALUE_DEPENDENCY"
               for e in payload.get("graph_edges", [])):
        raise ValueError("required context edge absent")


def main():
    cache = default_cache()
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest = accepted_catalog_sha256(catalog)
    results = []
    for label, sid, query, name in CASES:
        item = next(x for x in catalog.corpora if x.source_id == sid)
        results.append(compare(item, cache, digest, label, query, name))
    metric = next(x for x in results if x["label"] == "metric_intent")
    root = metric["metadata"]["modules"][0]["candidates"][0]["declaration_id"]
    if root != "lean:OAI.EditDistortion.cost_triangle":
        raise ValueError("unexpected metric candidate")
    cli = str(Path.home() / ".local/bin/repo-search")
    p = json.loads(subprocess.run(
        [cli, "query", "context", "openai-edit-distance", root, "--depth", "1",
         "--max-edges", "30", "--token-budget", "1000"],
        capture_output=True, text=True, timeout=90, check=True).stdout)
    validate_context(p, metric["metadata"], root)
    context = {k: p[k] for k in ("status", "target_id", "catalog_sha256",
                                "artifact_identity", "source_revision")}
    context["sha256"] = sha256(json.dumps(p, sort_keys=True, ensure_ascii=False,
                                         separators=(",", ":")).encode()).hexdigest()
    print(json.dumps({"schema": "theseus.module-discovery-research.v1",
                      "catalog_sha256": digest,
                      "scope": "three verified local split projections, not full federation",
                      "baseline": "search_connection evidence mode top5, normalized alternative, known exact control",
                      "cases": results, "live_context": context,
                      "boundary": "metadata only; no automatic semantic rewrite or agent task evaluation"},
                     indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
