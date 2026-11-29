"""Shared structural and identity checks for exact graph extraction receipts."""
from __future__ import annotations

from dataclasses import dataclass

from .json_contract import require_fields, require_string, strict_json_loads
from .lake_module_paths import (
    MODULE_PATH_RECEIPT_SCHEMAS,
    NATIVE_SHARD_RECEIPT_SCHEMA,
    validate_module_source_paths,
)
from .model import ProducerPin
from .sharding import validate_shard_receipt_entries


class ReceiptMismatch(ValueError):
    """Receipt identity differs from independently expected identity."""


@dataclass(frozen=True)
class GraphReceipt:
    raw_sha256: str
    module_source_paths: dict[str, str] | None


def _digest(value: object, field: str) -> str:
    digest = require_string(value, field)
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError(f"invalid {field}")
    return digest


def verify_graph_receipt(
    data: bytes, *, source: dict[str, object], root_modules: tuple[str, ...],
    producer: ProducerPin, archive: bool = False,
    raw_sha256: str | None = None,
    materialization: dict[str, str] | None = None,
) -> GraphReceipt:
    receipt = strict_json_loads(data.decode("utf-8"))
    if not isinstance(receipt, dict):
        raise TypeError("receipt root must be an object")
    observed = require_fields(receipt.get("observed"), "observed", {"lean_toolchain"})
    if not require_string(observed["lean_toolchain"], "observed.lean_toolchain").strip():
        raise ValueError("empty observed lean_toolchain")
    schema = receipt.get("schema")
    extra = set()
    if archive:
        if schema != "theseus.raw-depgraph-receipt.v3":
            raise ReceiptMismatch("unsupported archive receipt schema")
        extra = {"materialization"}
    elif schema == "theseus.raw-depgraph-receipt.v4":
        extra = {"shards"}
    elif schema in MODULE_PATH_RECEIPT_SCHEMAS:
        extra = {"module_source_paths"}
        if schema == NATIVE_SHARD_RECEIPT_SCHEMA:
            extra.add("shards")
    elif schema != "theseus.raw-depgraph-receipt.v2":
        raise ReceiptMismatch("unsupported Git receipt schema")
    required = {"schema", "source", "scope", "producer", "observed", "raw_depgraph"} | extra
    if set(receipt) != required:
        if schema == "theseus.raw-depgraph-receipt.v4":
            raise ValueError("sharded receipt has unexpected or missing fields")
        raise ReceiptMismatch("receipt has unexpected or missing fields")
    expected = {
        "source": source,
        "scope": {"root_modules": list(root_modules)},
        "producer": {"kind": producer.kind, "tool_repo": producer.tool_repo,
                     "tool_commit": producer.tool_commit, "tool_hash": producer.tool_hash},
    }
    for key, value in expected.items():
        if receipt[key] != value:
            raise ReceiptMismatch(f"{key} mismatch")
    raw = require_fields(receipt["raw_depgraph"], "raw_depgraph", {"sha256"})
    digest = _digest(raw["sha256"], "raw depgraph hash")
    if raw_sha256 is not None and digest != raw_sha256:
        raise ReceiptMismatch("raw depgraph hash mismatch")
    if archive:
        evidence = require_fields(receipt["materialization"], "materialization",
                                  {"tree_sha256", "member_manifest_sha256"})
        for key, value in evidence.items():
            _digest(value, key)
        if materialization is not None and evidence != materialization:
            raise ReceiptMismatch("materialization mismatch")
    if schema in ("theseus.raw-depgraph-receipt.v4", NATIVE_SHARD_RECEIPT_SCHEMA):
        validate_shard_receipt_entries(receipt["shards"])
    paths = None
    if schema in MODULE_PATH_RECEIPT_SCHEMAS:
        paths = validate_module_source_paths(receipt["module_source_paths"])
    return GraphReceipt(digest, paths)
