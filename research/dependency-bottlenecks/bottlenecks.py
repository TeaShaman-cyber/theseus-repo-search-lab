"""Research: shared shortest witnesses versus bounded single-vertex cuts."""
from collections import defaultdict, deque
from collections.abc import Iterable, Sequence


def reverse_paths(edges: Iterable[tuple[str, str]], target: str, depth: int,
                  removed: str | None = None) -> dict[str, list[str]]:
    incoming: dict[str, set[str]] = defaultdict(set)
    for a, b in edges:
        if removed not in (a, b):
            incoming[b].add(a)
    paths = {target: [target]}
    queue = deque([target])
    while queue:
        node = queue.popleft()
        if len(paths[node])-1 >= depth:
            continue
        for prior in sorted(incoming[node]):
            if prior not in paths:
                paths[prior] = [prior, *paths[node]]
                queue.append(prior)
    return paths


def analyze(edges: Sequence[tuple[str, str]], target: str, candidates: Sequence[str],
            depth: int, complete: bool) -> dict[str, object]:
    """Inputs are already verified, typed value-edge endpoints from one graph.

    Cut means only no alternate path within depth in the complete indexed
    scope. A truncated graph cannot establish that negative observation.
    """
    if not 0 <= depth <= 5 or type(complete) is not bool or len(edges) > 500:
        raise ValueError("invalid bounded graph")
    if not 1 <= len(candidates) <= 32 or len(set(candidates)) != len(candidates):
        raise ValueError("invalid candidate inventory")
    paths = reverse_paths(edges, target, depth)
    witnessed = {c: paths[c] for c in sorted(candidates) if c in paths}
    supports: dict[str, list[str]] = defaultdict(list)
    for candidate, path in witnessed.items():
        for node in path[1:-1]:
            supports[node].append(candidate)
    rows = []
    for node, members in sorted(supports.items()):
        alternatives = reverse_paths(edges, target, depth, removed=node)
        bypasses = {c: alternatives[c] for c in members if c in alternatives}
        missing = [c for c in members if c not in alternatives]
        rows.append({"node": node, "witness_candidates": members,
                     "bounded_cut_candidates": missing if complete else [],
                     "unknown_candidates": [] if complete else missing,
                     "bypass_paths": bypasses})
    return {"paths": witnessed, "unwitnessed": sorted(set(candidates)-witnessed.keys()),
            "intermediates": rows, "complete_within_scope": complete, "depth": depth}
