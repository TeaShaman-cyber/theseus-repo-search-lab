"""Research-only bounded discovery; no provider credentials or new query semantics."""
import argparse
import json
import subprocess
from pathlib import Path


def discover(run, query, *, context_limit=2, source=None, mode="discovery"):
    if not 1 <= context_limit <= 2:
        raise ValueError("context_limit must be 1..2")
    if mode not in ("discovery", "evidence"):
        raise ValueError("mode must be discovery or evidence")
    args = ("graph-search", "--limit", "5", "--depth", "2", "--mode", mode)
    if source is not None:
        args += ("--source", source)
    initial = run(*args, "--", query)
    result = {"schema": "research.discovery-orchestration.v1",
              "status": initial["status"], "discovery": initial,
              "contexts": [], "omitted_exact": [],
              "bounds": {"context_limit": context_limit, "context_token_budget": 1000,
                         "context_depth": 1, "context_max_edges": 30}}
    hits = initial.get("hits", [])
    if not hits:
        return result
    exact = {}
    for hit in hits:
        root = hit.get("declaration_id")
        if root and root.startswith("lean:") and 5 < len(root) <= 512 and "\x00" not in root:
            exact.setdefault((hit["source_id"], root), hit)
    selected = list(exact.values())[:context_limit]
    result["omitted_exact"] = [{"source_id": h["source_id"], "root": h["declaration_id"]}
                               for h in list(exact.values())[context_limit:]]
    if not selected or len(selected) != len(exact) or initial.get("graph_status") != "FOUND":
        result["status"] = "DEGRADED"
    for hit in selected:
        sid, root = hit["source_id"], hit["declaration_id"]
        row = {"source_id": sid, "root": root, "candidate_id": hit["candidate_id"]}
        if (sid.startswith("-") or "\x00" in sid or not hit.get("artifact_identity")
                or not initial.get("catalog_sha256") or not hit.get("source_revision", hit.get("source_commit"))
                or hit["candidate_id"] != f"{sid}::{root}"):
            row["status"] = "BLOCKED_IDENTITY"
        else:
            evidence = run("context", sid, root, "--depth", "1", "--max-edges", "30",
                           "--token-budget", "1000")
            if evidence["status"] in ("UNAVAILABLE", "BLOCKED", "ERROR"):
                row["status"] = evidence["status"]
                row["failure"] = evidence
            elif (evidence.get("source_id"), evidence.get("artifact_identity"),
                  evidence.get("catalog_sha256"), evidence.get("source_revision"),
                  evidence.get("target_id")) != (
                      sid, hit["artifact_identity"], initial["catalog_sha256"],
                      hit.get("source_revision", hit.get("source_commit")), root):
                row["status"] = "BLOCKED_IDENTITY"
            else:
                row.update(status=evidence["status"], evidence=evidence)
        result["contexts"].append(row)
        if row["status"] != "FOUND":
            result["status"] = "DEGRADED"
    return result


def query_cli(*args):
    root = Path(__file__).resolve().parents[2]
    try:
        completed = subprocess.run([str(root / "tools/repo-search"), "query", *args],
                                   cwd=root, capture_output=True, text=True, timeout=60, check=False)
    except subprocess.TimeoutExpired:
        return {"status": "UNAVAILABLE", "code": "QUERY_TIMEOUT"}
    try:
        payload = json.loads(completed.stdout if completed.returncode == 0 else completed.stderr)
        if not isinstance(payload, dict) or not isinstance(payload.get("status"), str):
            raise TypeError("invalid query envelope")
        if completed.returncode and payload["status"] not in ("BLOCKED", "UNAVAILABLE", "DEGRADED", "ERROR"):
            raise ValueError("unexpected failure status")
        return payload
    except (ValueError, TypeError):
        return {"status": "ERROR", "code": "INVALID_QUERY_RESPONSE"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--source")
    parser.add_argument("--mode", choices=("discovery", "evidence"), default="discovery")
    parser.add_argument("--context-limit", type=int, choices=(1, 2), default=2)
    args = parser.parse_args()
    print(json.dumps(discover(query_cli, args.query, context_limit=args.context_limit,
                              source=args.source, mode=args.mode), sort_keys=True, ensure_ascii=False))


if __name__ == "__main__":
    main()
