#!/usr/bin/env python3
"""A pinned plan for independently recoverable Lean graph extraction jobs."""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path

from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.model import ProducerPin
from theseus_repo_search.native_shards import merge_native_shard_checkpoints
from theseus_repo_search.producer_config import (
    LeanGitSource,
    RunnerPins,
    load_lean_source,
    load_runner_pins,
)

_MODULE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")


@dataclass(frozen=True)
class Plan:
    descriptor: Path
    runner_path: Path
    source: LeanGitSource
    runner: RunnerPins
    groups: tuple[tuple[str, ...], ...]

    @property
    def complete_scope(self) -> bool:
        return set(self.source.root_modules) <= {root for group in self.groups for root in group}


def _config_path(value: object, root: Path, parent: str) -> Path:
    if not isinstance(value, str) or not re.fullmatch(r"producer/" + parent + r"/[a-zA-Z0-9_-]+\.json", value):
        raise ValueError("invalid pinned configuration path")
    p = root / value
    if p.resolve() != p or not p.is_file():
        raise ValueError("configuration must be a regular file inside checkout")
    return p


def read_plan(path: Path, root: Path) -> Plan:
    root = root.resolve()
    path = _config_path(str(path.absolute().relative_to(root)), root, "pilots")
    value = strict_json_loads(path.read_text())
    if not isinstance(value, dict) or set(value) != {"schema", "source_descriptor", "runner_config", "groups"} or value["schema"] != "theseus.native-shard-plan.v1":
        raise ValueError("invalid shard plan schema")
    descriptor = _config_path(value["source_descriptor"], root, "sources")
    runner_path = _config_path(value["runner_config"], root, "runners")
    source = load_lean_source(descriptor)
    runner = load_runner_pins(runner_path)
    if not isinstance(source, LeanGitSource) or source.source_subdir:
        raise ValueError("native shard plan requires Git project root")
    groups = value["groups"]
    if not isinstance(groups, list) or not 1 <= len(groups) <= 64:
        raise ValueError("invalid shard group count")
    seen: set[str] = set()
    result = []
    for group in groups:
        if not isinstance(group, list) or not 1 <= len(group) <= 128:
            raise ValueError("invalid shard root count")
        for name in group:
            if not isinstance(name, str) or not _MODULE.fullmatch(name) or name in seen:
                raise ValueError("invalid or repeated shard root")
            if not any(name == prefix or name.startswith(prefix + ".") for prefix in source.root_modules):
                raise ValueError("shard root outside scope")
            seen.add(name)
        result.append(tuple(group))
    return Plan(descriptor, runner_path, source, runner, tuple(result))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("matrix", "worker", "merge"))
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--index", type=int)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--checkpoints", type=Path)
    a = p.parse_args()
    root = Path.cwd().resolve()
    plan = read_plan(a.plan, root)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.command == "matrix":
        (a.out / "matrix.json").write_text(json.dumps(list(range(1, len(plan.groups)))))
    elif a.command == "worker":
        if a.index is None or not 0 <= a.index < len(plan.groups):
            raise ValueError("unknown shard index")
        (a.out / "roots.json").write_text(json.dumps(plan.groups[a.index]) + "\n")
        (a.out / "descriptor.txt").write_text(str(plan.descriptor.relative_to(root)) + "\n")
        (a.out / "runner.txt").write_text(str(plan.runner_path.relative_to(root)) + "\n")
    else:
        if a.checkpoints is None:
            raise ValueError("checkpoint directory required")
        s, r = plan.source, plan.runner
        raw, receipt = merge_native_shard_checkpoints(
            a.checkpoints, source={"repo": s.source_repo, "commit": s.source_commit, "subdir": s.source_subdir},
            scope=s.root_modules, producer=ProducerPin("lean-dep-viz", r.extractor_repo, r.extractor_commit, r.extractor_main_sha256),
            planned_roots=plan.groups,
        )
        (a.out / "raw-depgraph.json").write_bytes(raw)
        if plan.complete_scope:
            (a.out / "raw-depgraph-receipt.json").write_bytes(receipt)
        else:
            # A partial plan is valuable evidence, but must not be consumable
            # as an authoritative artifact with the descriptor's broader scope.
            value = strict_json_loads(receipt.decode())
            if not isinstance(value, dict):
                raise TypeError("merged receipt must be an object")
            value["schema"] = "theseus.native-shard-pilot.v1"
            value["complete_scope"] = False
            (a.out / "pilot-receipt.json").write_text(json.dumps(value, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
