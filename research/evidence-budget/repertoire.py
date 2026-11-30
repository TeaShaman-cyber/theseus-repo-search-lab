"""Research-only selection methods: distinct structural objectives, no inferred relevance."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from fractions import Fraction

from pilot import CASES, query

from theseus_repo_search.helper_evidence_packet import (
    assemble_packet,
    expand_packet,
    packet_bytes,
)

OBJECTIVES = ("edges", "paths", "entrances")
HOLDOUTS = (
    ("zeta23", "lean:RHLinalg.frobSq", 3),
    ("leanprover-community-flt-regular", "lean:FltRegular.FltRegular.flt_regular", 3),
    ("provenance-lean", "lean:AnnotatedDatabase.toComposite", 3),
)


@dataclass(frozen=True)
class Metrics:
    size: int
    edges: int
    paths: int
    entrances: int

    def value(self, objective: str) -> int:
        if objective not in OBJECTIVES:
            raise ValueError("unknown objective")
        return int(getattr(self, objective))


def dominates(a: Metrics, b: Metrics) -> bool:
    av = (-a.size, a.edges, a.paths, a.entrances)
    bv = (-b.size, b.edges, b.paths, b.entrances)
    return av != bv and all(x >= y for x, y in zip(av, bv, strict=True))


def exact_frontier(metrics: Mapping[int, Metrics], budget: int) -> list[int]:
    # Equal objective/cost vectors have one representative, not duplicate choices.
    representatives: dict[Metrics, int] = {}
    for mask, value in sorted(metrics.items()):
        if value.size <= budget:
            representatives.setdefault(value, mask)
    return sorted(mask for value, mask in representatives.items()
                  if not any(dominates(other, value) for other in representatives))


def select_oracle(metrics: Mapping[int, Metrics], budget: int, objective: str) -> int:
    return max((m for m, v in metrics.items() if v.size <= budget),
               key=lambda m: (metrics[m].value(objective), -metrics[m].size, -m))


def select_greedy(measure: Callable[[int], Metrics], n: int, budget: int, objective: str) -> int:
    mask = 0
    while True:
        current = measure(mask)
        options = []
        for i in range(n):
            if mask & (1 << i):
                continue
            trial = mask | (1 << i)
            value = measure(trial)
            gain = value.value(objective) - current.value(objective)
            if value.size <= budget and gain > 0:
                options.append((Fraction(gain, max(1, value.size-current.size)),
                                value.value(objective), -value.size, -trial))
        if not options:
            return mask
        mask = -max(options)[-1]


def evaluate(rank, context):
    rows = rank["ranked"]
    n = len(rows)
    if not 1 <= n <= 12:
        raise ValueError("pilot requires 1..12 witnessed candidates")
    cache = {}
    full = (1 << n)-1

    def measure(mask):
        if mask not in cache:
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
            edge_keys = {packet_bytes(e) for r in selected for e in r["path"]}
            entrances = {packet_bytes(r["path"][-1]) for r in selected if r["path"]}
            cache[mask] = Metrics(len(packet_bytes(envelope)), len(edge_keys), len(selected), len(entrances))
        return cache[mask]

    minimum, maximum = measure(0).size, measure(full).size
    results = []
    for fraction in (25, 50, 75):
        budget = minimum + (maximum-minimum)*fraction//100
        prefix = max((m for i in range(n+1) if measure(m := (1 << i)-1).size <= budget),
                     key=int.bit_count)
        choices = {objective: select_greedy(measure, n, budget, objective) for objective in OBJECTIVES}
        results.append((budget, prefix, choices))
    heuristic_evaluations = len(cache)
    for mask in range(full+1):
        measure(mask)

    def row(mask):
        return {**asdict(cache[mask]), "selected": [r["candidate_id"] for i, r in enumerate(rows)
                                                  if mask & (1 << i)]}

    return {"ranked_candidates": n, "full": row(full), "subsets": len(cache),
            "heuristic_subset_evaluations": heuristic_evaluations,
            "budgets": [{"budget": budget, "prefix": row(prefix),
                         "greedy": {k: row(v) for k, v in choices.items()},
                         "oracle": {k: row(select_oracle(cache, budget, k)) for k in OBJECTIVES},
                         "frontier": [row(m) for m in exact_frontier(cache, budget)]}
                        for budget, prefix, choices in results]}


def main():
    for sid, target, depth in (*CASES, *HOLDOUTS):
        cohort = "holdout" if (sid, target, depth) in HOLDOUTS else "development"
        graph = query("rdeps", sid, target, "--depth", str(depth), "--max-edges", "500")
        candidates = sorted({e["source_id"] for e in graph["edges"]
                             if e["relation"] == "value_dependency" and e["source_id"] != target})[:12]
        result = {"source": sid, "target": target, "depth": depth, "cohort": cohort,
                  "graph_status": graph["status"], "candidates": candidates,
                  "artifact_identity": graph["artifact_identity"], "catalog_sha256": graph["catalog_sha256"]}
        if not candidates:
            print(json.dumps({**result, "status": "NO_CANDIDATES"}, sort_keys=True), flush=True)
            continue
        args = [arg for c in candidates for arg in ("--candidate", c)]
        rank = query("rank-branches", sid, target, "--depth", str(depth), "--max-edges", "500", *args)
        context = query("context", sid, target, "--depth", "0")
        result.update(rank_status=rank["status"], context_status=context["status"], unwitnessed=rank["unwitnessed"],
                      input_sha256=hashlib.sha256(packet_bytes([rank, context])).hexdigest())
        if rank["ranked"]:
            result.update(evaluate(rank, context))
        else:
            result["status"] = "NO_WITNESSES"
        print(json.dumps(result, sort_keys=True, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
