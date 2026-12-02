"""Compare legacy and exact-name export of the same compiled Lean environment."""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from theseus_repo_search.normalize import normalize_leandepviz


LEAN_PREFIX = "lean:"


def legacy_ambiguities(legacy_nodes, endpoints):
    aliases: dict[str, set[str]] = defaultdict(set)
    legacy_modules: dict[str, str] = {}
    for r in legacy_nodes:
        aliases[r["name"]].add(r["fullName"])
        legacy_modules[r["fullName"]] = r["module"]
    ambiguous: dict[str, list[str]] = {}
    for name in sorted(endpoints - legacy_modules.keys()):
        candidates = aliases[name]
        synthetic = {c for c in candidates if c == legacy_modules[c] + "." + name}
        if len(candidates) > 1 and len(synthetic) != 1:
            ambiguous[name] = sorted(candidates)

    return ambiguous


def compare_exports(legacy, exact, roots):
    def canonical(row):
        return json.dumps(row, sort_keys=True, ensure_ascii=False)

    def old_name(row):
        name = row["fullName"]
        module = row["module"]
        return name if "." in name or module in ("", "_unknown_") else module + "." + name

    old_rows = Counter(canonical({**r, "fullName": old_name(r)}) for r in exact["nodes"])
    if old_rows != Counter(map(canonical, legacy["nodes"])):
        raise ValueError("node metadata differs beyond legacy identity representation")
    if Counter(map(canonical, exact["edges"])) != Counter(map(canonical, legacy["edges"])):
        raise ValueError("raw edge multiset differs")
    modules = {r["fullName"]: r["module"] for r in exact["nodes"]}
    if len(modules) != len(exact["nodes"]):
        raise ValueError("duplicate exact name")
    endpoints = {r[k] for r in exact["edges"] for k in ("source", "target")}
    if not endpoints <= modules.keys():
        raise ValueError("raw endpoint lacks exact node")
    ambiguous = legacy_ambiguities(legacy["nodes"], endpoints)

    def in_scope(module):
        return any(module == root or module.startswith(root + ".") for root in roots)

    expected_nodes = {LEAN_PREFIX + name for name, module in modules.items() if in_scope(module)}
    expected_edges = {
        (LEAN_PREFIX + r["target"], LEAN_PREFIX + r["source"], r["kind"] + "_dependency")
        for r in exact["edges"]
        if in_scope(modules[r["source"]]) and in_scope(modules[r["target"]])
    }
    nodes, edges = normalize_leandepviz(
        exact, source_commit="comparison", root_modules=tuple(roots), producer_ref="comparison")
    if {n.id for n in nodes} != expected_nodes or {
        (e.source_id, e.target_id, e.relation) for e in edges
    } != expected_edges:
        raise ValueError("normalized graph differs from exact endpoint projection")
    return {"raw_nodes": len(modules), "raw_edges": len(exact["edges"]),
            "changed_node_names": sum(old_name(r) != r["fullName"] for r in exact["nodes"]),
            "normalized_nodes": len(nodes), "normalized_edges": len(edges),
            "legacy_ambiguous": ambiguous}


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", type=Path, required=True)
    parser.add_argument("--exact", type=Path, required=True)
    parser.add_argument("--descriptor", type=Path, required=True)
    args = parser.parse_args(argv)
    roots = json.loads(args.descriptor.read_text())["root_modules"]
    result = compare_exports(json.loads(args.legacy.read_text()), json.loads(args.exact.read_text()), roots)
    print(json.dumps(result, indent=2, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
