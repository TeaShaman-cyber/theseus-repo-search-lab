"""Independent relational check of the bounded discovery execution trace."""
import argparse
import itertools
import json
import subprocess
import tempfile
from pathlib import Path

from discovery_orchestration import discover

# SQL declares forbidden observations, independently of the Python status table.
VIOLATIONS = """
WITH traces AS (SELECT * FROM read_json_auto({path})),
violations AS (
    SELECT scenario, 'call_budget_or_coverage' AS rule FROM traces
    WHERE graph_calls <> 1 OR context_calls <> least(exact_count, budget)
       OR omitted <> greatest(exact_count - budget, 0)
    UNION ALL
    SELECT scenario, 'identity_leak' FROM traces
    WHERE wrong_identity AND accepted_contexts > 0
    UNION ALL
    SELECT scenario, 'false_completeness' FROM traces
    WHERE status IN ('FOUND', 'CANDIDATE') AND (
        graph_status <> 'FOUND' OR exact_count = 0 OR exact_count > budget
        OR context_status <> 'FOUND' OR wrong_identity OR lexical_partial)
    UNION ALL
    SELECT scenario, 'lost_lexical_evidence' FROM traces
    WHERE NOT preserved
    UNION ALL
    SELECT scenario, 'unjustified_no_signal' FROM traces
    WHERE status = 'UNKNOWN' AND (exact_count > 0 OR lexical_partial)
)
SELECT * FROM violations ORDER BY scenario, rule
"""


def collect(*, native=False):
    if native:
        from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus, accepted_catalog_sha256
        from theseus_repo_search.helper_discovery import compose_discovery

        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "example/repo", (
            AcceptedCorpus("c", "tag", "asset", "receipt", "descriptor", "a"*64, "b"*64),))
        digest, artifact = accepted_catalog_sha256(catalog), "a"*64
    else:
        digest, artifact = "cat", "a"
    records = []
    for exact_count, budget, graph_status, context_status, wrong_identity, lexical_partial in itertools.product(
            range(4), (1, 2), ("FOUND", "DEGRADED", "UNAVAILABLE"),
            ("FOUND", "DEGRADED", "UNAVAILABLE"), (False, True), (False, True)):
        hits = [{"source_id": "c", "candidate_id": f"c::lean:{i}",
                 "declaration_id": f"lean:{i}", "source_commit": "r", "artifact_identity": artifact}
                for i in range(exact_count)]
        initial = {"status": "DEGRADED" if lexical_partial or (hits and graph_status != "FOUND")
                   else "CANDIDATE" if hits else "UNKNOWN",
                   "graph_status": graph_status if hits else "NOT_RUN",
                   "catalog_sha256": digest, "hits": hits}
        calls = []

        def run(*args, calls=calls, initial=initial, context_status=context_status, wrong_identity=wrong_identity):
            calls.append(args)
            if args[0] == "graph-search":
                return initial
            return {"status": context_status, "source_id": "c", "target_id": args[2],
                    "source_revision": "r", "catalog_sha256": digest,
                    "artifact_identity": "wrong" if wrong_identity else artifact}

        if native:
            # Count the discovery payload input once; the actual CLI integration is tested separately.
            run("graph-search")
            result = compose_discovery(catalog, initial, lambda source, root: run("context", source, root),
                                       context_limit=budget)
        else:
            result = discover(run, "q", context_limit=budget)
        records.append({"scenario": len(records), "exact_count": exact_count, "budget": budget,
                        "graph_status": initial["graph_status"], "context_status": context_status,
                        "wrong_identity": wrong_identity, "lexical_partial": lexical_partial,
                        "graph_calls": sum(c[0] == "graph-search" for c in calls),
                        "context_calls": sum(c[0] == "context" for c in calls),
                        "omitted": len(result["omitted_exact"]),
                        "accepted_contexts": sum("evidence" in c for c in result["contexts"]),
                        "status": result["status"], "preserved": result["discovery"] == initial})
    return records


def violations(records):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "trace.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in records))
        literal = "'" + str(path).replace("'", "''") + "'"
        result = subprocess.run(["duckdb", "-no-init", "-no-stdin", "-json", ":memory:",
                                 "-c", VIOLATIONS.format(path=literal)],
                                capture_output=True, text=True, timeout=30, check=True)
        return json.loads(result.stdout or "[]")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true", help="check the native composer rather than the historical pilot")
    args = parser.parse_args()
    rows = collect(native=args.native)
    observed = violations(rows)
    if observed:
        raise ValueError(f"Trace violations: {observed}")
    # Deliberately corrupt one trace per rule. The SQL must reject each.
    samples = {
        "call_budget_or_coverage": {**rows[0], "context_calls": 1},
        "identity_leak": {**rows[0], "wrong_identity": True, "accepted_contexts": 1},
        "false_completeness": {**rows[0], "status": "FOUND"},
        "lost_lexical_evidence": {**rows[0], "preserved": False},
        "unjustified_no_signal": {**rows[0], "lexical_partial": True, "status": "UNKNOWN"},
    }
    negative = []
    for rule, row in samples.items():
        if rule not in {v["rule"] for v in violations([row])}:
            raise ValueError(f"SQL negative control not rejected: {rule}")
        negative.append(rule)
    print(json.dumps({"scenarios": len(rows), "violations": observed,
                      "negative_controls_rejected": negative}, sort_keys=True))


if __name__ == "__main__":
    main()
