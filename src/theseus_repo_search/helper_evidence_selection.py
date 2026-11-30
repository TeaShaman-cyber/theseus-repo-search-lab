"""Explicit structural objectives over whole witnessed paths, never semantic utility."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction

from .errors import RepoSearchError
from .helper_evidence_packet import (
    assemble_packet,
    packet_bytes,
    validate_packet_bounds,
)

OBJECTIVES = ("edges", "paths", "entrances")
ALGORITHMS = ("exact", "greedy")


def validate_selection(objective: str, algorithm: str, count: int,
                       source_token_budget: int, max_bytes: int) -> None:
    validate_packet_bounds(source_token_budget, max_bytes)
    if objective not in OBJECTIVES or algorithm not in ALGORITHMS:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "explicit objective and algorithm required")
    limit = 12 if algorithm == "exact" else 32
    if not 1 <= count <= limit:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", f"{algorithm} requires 1..{limit} candidates")


@dataclass(frozen=True)
class Measurement:
    size: int
    value: int


def _greedy(measure: Callable[[int], Measurement], count: int, budget: int) -> int:
    mask = 0
    while True:
        current = measure(mask)
        choices = []
        for i in range(count):
            if mask & (1 << i):
                continue
            trial = mask | (1 << i)
            value = measure(trial)
            gain = value.value - current.value
            if value.size <= budget and gain > 0:
                choices.append((Fraction(gain, max(1, value.size-current.size)),
                                value.value, -value.size, -trial))
        if not choices:
            return mask
        mask = -max(choices)[-1]


def _exact(measure: Callable[[int], Measurement], count: int, budget: int) -> int:
    best = (0, -measure(0).size, 0)
    for mask in range(1, 1 << count):
        value = measure(mask)
        if value.size <= budget:
            best = max(best, (value.value, -value.size, -mask))
    return -best[2]


def _metrics(rows: list[dict[str, object]]) -> dict[str, int]:
    edges: set[bytes] = set()
    entrances: set[bytes] = set()
    for row in rows:
        path = row["path"]
        if not isinstance(path, list):
            raise RepoSearchError("BLOCKED_PACKET", "invalid witnessed path")
        edges.update(packet_bytes(edge) for edge in path)
        if path:
            entrances.add(packet_bytes(path[-1]))
    return {"edges": len(edges), "paths": len(rows), "entrances": len(entrances)}


def _envelope(ranking: dict[str, object], context: dict[str, object],
              selected: list[dict[str, object]], omitted: list[object], *,
              objective: str, algorithm: str, source_token_budget: int,
              max_bytes: int) -> dict[str, object]:
    packet = assemble_packet({**ranking, "ranked": selected}, context,
                             source_token_budget=source_token_budget, max_bytes=262144)
    return {"schema": "theseus.repo-search.evidence-selection.v1",
            "status": "DEGRADED" if omitted else packet["status"],
            "selection_status": "PARTIAL" if omitted else "COMPLETE",
            "objective": objective, "algorithm": algorithm, "max_bytes": max_bytes,
            "optimality": "EXACT_WITNESSED_SUBSETS" if algorithm == "exact" else "NOT_GUARANTEED",
            "metrics": _metrics(selected), "omitted_candidates": omitted, "packet": packet}


def select_evidence(ranking: dict[str, object], context: dict[str, object], *,
                    objective: str, algorithm: str, source_token_budget: int,
                    max_bytes: int) -> dict[str, object]:
    """Consume trusted rank/context results from the same verified query connection."""
    rows = ranking.get("ranked")
    unwitnessed = ranking.get("unwitnessed")
    if not isinstance(rows, list) or not isinstance(unwitnessed, list):
        raise RepoSearchError("BLOCKED_PACKET", "invalid candidate inventory")
    validate_selection(objective, algorithm, len(rows)+len(unwitnessed),
                       source_token_budget, max_bytes)

    def render(mask: int) -> dict[str, object]:
        selected = [row for i, row in enumerate(rows) if mask & (1 << i)]
        omitted = [row["candidate_id"] for i, row in enumerate(rows) if not mask & (1 << i)]
        return _envelope(ranking, context, selected, omitted, objective=objective,
                         algorithm=algorithm, source_token_budget=source_token_budget, max_bytes=max_bytes)

    empty = render(0)
    if len(packet_bytes(empty)) > max_bytes:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "empty selection exceeds packet byte budget")
    cache: dict[int, Measurement] = {0: Measurement(len(packet_bytes(empty)), 0)}

    def measure(mask: int) -> Measurement:
        if mask not in cache:
            try:
                envelope = render(mask)
            except RepoSearchError as exc:
                # A subset whose inner packet already exceeds the maximum cannot fit the outer bound.
                if exc.code != "BLOCKED_QUERY_BOUNDS":
                    raise
                cache[mask] = Measurement(262145, 0)
            else:
                metrics = envelope["metrics"]
                if not isinstance(metrics, dict):
                    raise TypeError("invalid selection metrics")
                cache[mask] = Measurement(len(packet_bytes(envelope)), int(metrics[objective]))
        return cache[mask]

    choose = _exact if algorithm == "exact" else _greedy
    mask = choose(measure, len(rows), max_bytes)
    result = render(mask)
    if len(packet_bytes(result)) > max_bytes:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "selection exceeds packet byte budget")
    return result
