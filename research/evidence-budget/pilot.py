"""Compare bounded whole-path selection against an exact small-set oracle.

Run from repository root with the normal query profile and PYTHONPATH=src.
No model calls. No source text is persisted by this script.
"""
import hashlib
import itertools
import json
import subprocess
from fractions import Fraction

from theseus_repo_search.helper_evidence_packet import (
    assemble_packet,
    expand_packet,
    packet_bytes,
)

CASES = (
    ("poincare-proof-endpoints", "lean:PoincareMT.m75SmoothPoincare", 5),
    ("clrs-lean", "lean:CLRS.Chapter21.Analysis.Ackermann.root_height_le_inverseAckermann", 4),
    ("clrs-lean", "lean:CLRS.Chapter22.Graph.kahnAux_sound", 4),
    ("fixing-the-fixpoint", "lean:DBSP.StreamTheory.Incremental.incremental", 3),
)


def query(*args):
    return json.loads(subprocess.check_output(["./tools/repo-search", "query", *args]))


def evaluate(rank, context):
    rows = rank["ranked"]
    n = len(rows)
    assert 1 <= n <= 12
    # Every subset includes the target source, the original rank status and
    # an explicit omission inventory. Only paths are selected, never clipped.
    edges = [frozenset(packet_bytes(e) for e in r["path"]) for r in rows]
    full_mask = (1 << n) - 1

    def render(mask):
        selected = [r for i, r in enumerate(rows) if mask & (1 << i)]
        omitted = [r["candidate_id"] for i, r in enumerate(rows) if not mask & (1 << i)]
        packet = assemble_packet({**rank, "ranked": selected}, context,
                                 source_token_budget=4000, max_bytes=262144)
        envelope = {"schema": "research.whole-path-selection.v1",
                    "selection_status": "PARTIAL" if omitted else "COMPLETE",
                    "omitted_candidates": omitted, "packet": packet}
        recovered, source = expand_packet(packet)
        assert source == context
        assert recovered == {**rank, "ranked": selected}
        covered = frozenset().union(*(edges[i] for i in range(n) if mask & (1 << i)))
        return len(packet_bytes(envelope)), len(covered), len(selected)

    metrics = {mask: render(mask) for mask in range(full_mask + 1)}
    minimum = metrics[0][0]
    full_size = metrics[full_mask][0]
    results = []

    def score(mask):
        size, coverage, count = metrics[mask]
        return coverage, count, -size, -mask

    for fraction in (25, 50, 75):
        budget = minimum + (full_size - minimum) * fraction // 100
        feasible = {m for m, v in metrics.items() if v[0] <= budget}
        oracle = max(feasible, key=score)
        prefix = max((m for m in feasible if m & (m + 1) == 0), key=lambda m: m.bit_count())
        greedy = 0
        while True:
            options = [greedy | (1 << i) for i in range(n)
                       if not greedy & (1 << i) and greedy | (1 << i) in feasible]
            if not options:
                break

            def marginal(mask, base=greedy):
                size, coverage, _ = metrics[mask]
                return Fraction(coverage - metrics[base][1], max(1, size - metrics[base][0])), score(mask)

            greedy = max(options, key=marginal)
        result = {"budget_bytes": budget, "incremental_budget_percent": fraction}
        for name, mask in (("prefix", prefix), ("greedy", greedy), ("oracle", oracle)):
            size, coverage, count = metrics[mask]
            assert size <= budget
            result[name] = {"bytes": size, "unique_edges": coverage, "paths": count,
                            "selected": [r["candidate_id"] for i, r in enumerate(rows) if mask & (1 << i)]}
        assert score(oracle) >= score(prefix)
        assert score(oracle) >= score(greedy)
        results.append(result)
    return {"ranked_candidates": n, "full_unique_edges": metrics[full_mask][1],
            "minimum_bytes": minimum, "full_bytes": full_size, "subsets": len(metrics),
            "budgets": results}


def main():
    for sid, target, depth in CASES:
        graph = query("rdeps", sid, target, "--depth", str(depth), "--max-edges", "500")
        candidates = sorted({e["source_id"] for e in graph["edges"]
                             if e["relation"] == "value_dependency"
                             and e["source_id"] != target})[:12]
        if not candidates:
            print(json.dumps({"source": sid, "target": target, "status": "NO_CANDIDATES"}), flush=True)
            continue
        args = list(itertools.chain.from_iterable(("--candidate", c) for c in candidates))
        rank = query("rank-branches", sid, target, "--depth", str(depth), "--max-edges", "500", *args)
        context = query("context", sid, target, "--depth", "0")
        if not rank["ranked"]:
            print(json.dumps({"source": sid, "target": target, "status": "NO_WITNESSES"}), flush=True)
            continue
        result = {"source": sid, "target": target, "depth": depth,
                  "artifact_identity": rank["artifact_identity"], "catalog_sha256": rank["catalog_sha256"],
                  "rank_status": rank["status"], "context_status": context["status"],
                  "candidate_rule": "first 12 sorted unique reverse value-edge sources",
                  "candidate_ids": candidates, "unwitnessed": rank["unwitnessed"],
                  "input_sha256": hashlib.sha256(packet_bytes([rank, context])).hexdigest(),
                  **evaluate(rank, context)}
        print(json.dumps(result, sort_keys=True, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
