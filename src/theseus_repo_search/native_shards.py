"""Merge independently completed exact extraction checkpoints, preserving Lake paths."""
from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

from .json_contract import strict_json_loads
from .lake_module_paths import (
    MODULE_PATH_RECEIPT_SCHEMA,
    NATIVE_SHARD_RECEIPT_SCHEMA,
    validate_module_source_paths,
)
from .model import ProducerPin
from .normalize import normalize_leandepviz
from .raw_receipt import verify_graph_receipt
from .sharding import merge_raw_depgraph_shards


def _encode(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode()


def _merge_paths(paths: dict[str, str], incoming: dict[str, str]) -> None:
    for module, path in incoming.items():
        if module in paths and paths[module] != path:
            raise ValueError(f"conflicting native path: {module}")
        paths[module] = path


def merge_native_shard_checkpoints(
    root: Path, *, source: dict[str, object], scope: tuple[str, ...],
    producer: ProducerPin, planned_roots: tuple[tuple[str, ...], ...],
) -> tuple[bytes, bytes]:
    """Require every independently planned checkpoint; never infer complete coverage."""
    if not planned_roots or any(not group for group in planned_roots):
        raise ValueError("empty shard plan")
    flat = [name for group in planned_roots for name in group]
    if any(not isinstance(name, str) or not name for name in flat) or len(set(flat)) != len(flat):
        raise ValueError("invalid or repeated planned roots")
    expected = [f"shard-{i:03d}" for i in range(len(planned_roots))]
    if sorted(p.name for p in root.glob("shard-*")) != expected:
        raise ValueError("checkpoint inventory mismatch")
    graphs: list[dict[str, object]] = []
    evidence = []
    paths: dict[str, str] = {}
    owners: dict[str, str] = {}
    toolchain = None
    for index, group in enumerate(planned_roots):
        directory = root / expected[index]
        if strict_json_loads((directory / "roots.json").read_text()) != list(group):
            raise ValueError("checkpoint roots mismatch")
        raw = (directory / "raw-depgraph.json").read_bytes()
        receipt = (directory / "raw-depgraph-receipt.json").read_bytes()
        value = strict_json_loads(receipt.decode())
        if not isinstance(value, dict) or value.get("schema") != MODULE_PATH_RECEIPT_SCHEMA:
            raise ValueError("checkpoint requires native v5 receipt")
        checked = verify_graph_receipt(receipt, source=source, root_modules=scope,
                                       producer=producer, raw_sha256=sha256(raw).hexdigest())
        observation = value["observed"]
        if not isinstance(observation, dict):
            raise TypeError("checkpoint observation must be an object")
        observed = observation["lean_toolchain"]
        if toolchain is not None and toolchain != observed:
            raise ValueError("checkpoint toolchain mismatch")
        toolchain = observed
        graph = strict_json_loads(raw.decode())
        if not isinstance(graph, dict):
            raise TypeError("checkpoint graph must be an object")
        nodes, _ = normalize_leandepviz(graph, source_commit=str(source["commit"]),
                                       root_modules=scope, producer_ref=producer.tool_repo)
        incoming = checked.module_source_paths
        if incoming is None or set(incoming) != {n.module for n in nodes}:
            raise ValueError("checkpoint module inventory mismatch")
        _merge_paths(paths, incoming)
        for node in nodes:
            if owners.setdefault(node.id, node.module) != node.module:
                raise ValueError(f"conflicting module ownership: {node.id}")
        graphs.append(graph)
        evidence.append({"index": index, "root_modules": list(group),
                         "raw_depgraph_sha256": checked.raw_sha256,
                         "receipt_sha256": sha256(receipt).hexdigest()})
    raw = _encode(merge_raw_depgraph_shards(graphs))
    receipt = _encode({
        "schema": NATIVE_SHARD_RECEIPT_SCHEMA, "source": source,
        "scope": {"root_modules": list(scope)},
        "producer": {"kind": producer.kind, "tool_repo": producer.tool_repo,
                     "tool_commit": producer.tool_commit, "tool_hash": producer.tool_hash},
        "observed": {"lean_toolchain": toolchain},
        "raw_depgraph": {"sha256": sha256(raw).hexdigest()},
        "module_source_paths": validate_module_source_paths(paths), "shards": evidence,
    })
    return raw, receipt
