"""Optional bounded aggregate timings from the same authenticated GCE response."""
from __future__ import annotations

import json
from typing import Any

from .json_contract import strict_json_loads

HEADER = "x-theseus-search-timing-v1"
FIELDS = ("handler_ms", "attempts", "worker_sum_ms", "exact_sum_ms", "rank_sum_ms", "bind_sum_ms")
TRACE_FIELDS = ("gce_search_timing_calls", *("gce_search_" + key for key in FIELDS))
MAX_HEADER = 512
MAX_MS = 120_000


def parse_timing(raw: str | None) -> dict[str, int] | None:
    if raw is None or len(raw) > MAX_HEADER:
        return None
    try:
        row = strict_json_loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(row, dict) or set(row) != set(FIELDS):
        return None
    if any(type(v) is not int or not 0 <= v <= MAX_MS for v in row.values()):
        return None
    if not 1 <= row["attempts"] <= 64:
        return None
    if sum(row[k] for k in ("exact_sum_ms", "rank_sum_ms", "bind_sum_ms")) > row["worker_sum_ms"]:
        return None
    return row


def encode_timing(receipt: dict[str, Any], handler_ms: int) -> str | None:
    if receipt["status"] != "COMPLETE":
        return None
    rows = receipt["attempts"]
    if len(rows) != receipt["started"]:
        return None
    totals = {"handler_ms": handler_ms, "attempts": len(rows),
              "worker_sum_ms": sum(row["elapsed_ms"] for row in rows),
              "exact_sum_ms": 0, "rank_sum_ms": 0, "bind_sum_ms": 0}
    phases = {"EXACT_LOOKUP": "exact_sum_ms", "FTS_MATCH_RANK": "rank_sum_ms", "BIND_HITS": "bind_sum_ms"}
    for row in rows:
        for phase in row["phases"]:
            key = phases.get(phase["stage"])
            if key is not None:
                totals[key] += phase["elapsed_ms"]
    raw = json.dumps(totals, separators=(",", ":"))
    return raw if parse_timing(raw) is not None else None
