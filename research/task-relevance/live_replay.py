"""Replay the scoped and federated controlled vocabulary experiments."""
import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path

from task_relevance import ROOT, formal_query, witness_rank

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256, load_accepted_catalog


def validate_search(payload, digest, expected_count):
    if (payload.get("catalog_sha256") != digest
            or payload.get("searched_corpora") != expected_count
            or payload.get("unavailable_corpora") != 0
            or payload.get("status") not in {"FOUND", "UNKNOWN"}):
        raise ValueError("incomplete or mismatched live search")


def context_receipt(payload, identity, hit):
    if payload.get("status") != "FOUND" or any(payload.get(k) != v for k, v in identity.items()):
        raise ValueError("context identity/status mismatch")
    chunks = [c for c in payload["chunks"] if c.get("declaration_id") == identity["target_id"]]
    if (len(chunks) != 1 or not chunks[0].get("text")
            or sha256(chunks[0]["text"].encode()).hexdigest() != hit["text_sha256"]):
        raise ValueError("missing or different bound root chunk")
    return {"status": payload["status"], "target_id": identity["target_id"],
            "catalog_sha256": payload["catalog_sha256"],
            "artifact_identity": payload["artifact_identity"],
            "source_revision": payload["source_revision"],
            "graph_edges": len(payload["graph_edges"]), "omitted_chunks": payload["omitted_chunks"],
            "sha256": sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                        separators=(",", ":")).encode()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("scoped", "federation"), required=True)
    args = parser.parse_args()
    panel = json.loads((ROOT / "panel.json").read_text())
    vocabulary = json.loads((ROOT / "vocabulary.json").read_text())
    local = json.loads((ROOT / "265-replay.json").read_text())
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    digest = accepted_catalog_sha256(catalog)
    if panel["catalog_sha256"] != digest or local["catalog_sha256"] != digest:
        raise ValueError("catalog mismatch")
    cli = str(Path.home() / ".local/bin/repo-search")

    def run(*command):
        return json.loads(subprocess.run([cli, "query", *command], capture_output=True,
                                        text=True, timeout=100, check=True).stdout)

    scoped = args.scope == "scoped"
    rows = []
    items = {i.source_id: i for i in catalog.corpora}
    for task in panel["tasks"]:
        if task["gold_status"] != "KNOWN_WITNESS":
            continue
        source = task["source"]
        query = formal_query(vocabulary, source, task["query"])
        if query is None:
            raise ValueError("controlled formulation missing")
        options = ["--source", source] if scoped else []
        p = run("search", query, *options, "--mode", "evidence", "--limit", "5")
        validate_search(p, digest, 1 if scoped else len(items))
        hits = []
        for h in p["hits"]:
            sid = h["source_id"]
            if h.get("artifact_identity") != items[sid].artifact_identity or (scoped and sid != source):
                raise ValueError("hit identity mismatch")
            hits.append({"source_id": sid, "declaration_id": h.get("declaration_id"),
                         "source_row_id": h.get("source_row_id"), "source_path": h.get("source_path"),
                         "text_sha256": sha256(h["text"].encode()).hexdigest() if h.get("text") else None})
        rank = witness_rank(hits, task["gold"], source_id=source)
        row = {"task": task["id"], "query": query, "status": p["status"],
               "searched_corpora": p["searched_corpora"], "unavailable_corpora": p["unavailable_corpora"],
               "rank": rank, "hits": hits}
        if scoped:
            expected = next(x for x in local["tasks"] if x["task"] == task["id"])
            if rank is None or rank != expected["methods"]["controlled_evidence"]["rank"]:
                raise ValueError("scoped live/local rank mismatch")
            target = hits[rank - 1]["declaration_id"]
            identity = {"catalog_sha256": digest, "artifact_identity": items[source].artifact_identity,
                        "split_projection_sha256": items[source].split_projection_sha256,
                        "source_revision": vocabulary["source_revision"],
                        "source_id": source, "target_id": target}
            c = run("context", source, target, "--depth", "1", "--max-edges", "30",
                    "--token-budget", "1000")
            row["context"] = context_receipt(c, identity, hits[rank - 1])
        rows.append(row)
    print(json.dumps({"schema": "theseus.task-relevance-live.v1", "catalog_sha256": digest,
                      "scope": "explicit known source, top5, separate live context" if scoped else
                      "unscoped controlled query, all 43 accepted corpora, top5",
                      "tasks": rows}, indent=2))


if __name__ == "__main__":
    main()
