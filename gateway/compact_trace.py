"""Bounded OTLP protobuf projection of one existing local request trace.

No network, credential lookup, synthetic timings or mutation of the journal.
Only explicitly validated operational attributes leave the local trace format.
"""
import calendar
import json
import re
from datetime import datetime

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from stage_bridge import MAX_EVENTS, STAGES

MAX_ERRORS = 8
MAX_BYTES = 32768
SERVICE = "theseus-repo-search-mcp-local"
OPERATIONS = {"startup", "corpora", "search", "graph-search", "discover", "context", "structural-evidence"}
STATUSES = {"FOUND", "CANDIDATE", "UNKNOWN", "DEGRADED", "BLOCKED", "UNAVAILABLE",
            "ERROR", "NOT_RUN", "VALIDATED", "BLOCKED_IDENTITY", "NOT_CONFIGURED"}
ATTR = "repo_search."


def require(condition):
    if not condition:
        raise ValueError("INVALID_COMPACT_TRACE")


def hex_id(value, size):
    require(isinstance(value, str) and re.fullmatch(f"0x[0-9a-f]{{{size * 2}}}", value))
    raw = bytes.fromhex(value[2:])
    require(any(raw))
    return raw


def unix_ns(value):
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z", value)
    if match is None:
        raise ValueError("INVALID_COMPACT_TRACE")
    seconds = calendar.timegm(datetime.fromisoformat(match[1]).timetuple())
    return seconds * 1_000_000_000 + int((match[2] or "").ljust(9, "0"))


def bounded_int(value, maximum):
    require(type(value) is int and 0 <= value <= maximum)
    return value


def stage_attributes(value):
    require(isinstance(value, str) and len(value) <= 4096)
    rows = json.loads(value)
    require(isinstance(rows, dict) and set(rows) <= STAGES)
    result = {}
    total = 0
    for stage, row in sorted(rows.items()):
        require(isinstance(row, dict) and set(row) == {"calls", "errors", "duration_ns"})
        calls = bounded_int(row["calls"], MAX_EVENTS)
        errors = bounded_int(row["errors"], calls)
        duration = bounded_int(row["duration_ns"], calls * 120_000_000_000)
        total += calls
        for key, number in (("calls", calls), ("errors", errors), ("duration_ns", duration)):
            result[ATTR + "stage." + stage + "." + key] = number
    require(total <= MAX_EVENTS)
    return result


ENUMS = {"lexical_route": {"gce-reserve"}, "operation": OPERATIONS, "status": STATUSES, "lexical_status": STATUSES,
         "graph_status": STATUSES, "stage_status": {"OBSERVED", "PARTIAL", "NOT_REQUESTED", "NOT_OBSERVED"},
         "failure_layer": {"none", "TIMEOUT", "EXECUTION_ERROR", "CLI_ERROR", "CLI_RESULT"},
         "journal_status": {"RECORDED", "UNAVAILABLE"}, "outcome": {"OK", "ERROR"},
         "lexical_retry_outcome": {"RECOVERED", "FAILED"}}
COUNTS = {"elapsed_ms", "searched_corpora", "unavailable_corpora", "hits",
          "graph_seeds", "unbound_hits", "omitted_exact", "omitted_chunks",
          "lexical_retry_first_ms", "lexical_retry_second_ms", "graph_skipped", "context_skipped",
          "gce_search_calls", "gce_search_elapsed_ms", "gce_search_errors",
          "gce_lookup_calls", "gce_lookup_elapsed_ms", "gce_lookup_errors",
          "gce_search_timing_calls", "gce_search_handler_ms", "gce_search_attempts",
          "gce_search_worker_sum_ms", "gce_search_exact_sum_ms", "gce_search_rank_sum_ms", "gce_search_bind_sum_ms"}


def safe_attributes(row, ref):
    source = row["attributes"]
    require(isinstance(source, dict) and source.get(ATTR + "request_ref") == ref)
    result = {ATTR + "request_ref": ref}
    for key, allowed in ENUMS.items():
        if ATTR + key in source:
            value = source[ATTR + key]
            require(isinstance(value, str) and value in allowed)
            result[ATTR + key] = value
    for key in COUNTS:
        if ATTR + key in source:
            result[ATTR + key] = bounded_int(source[ATTR + key], 1_000_000_000)
    for key, length in (("cli_revision", 40), ("catalog_sha256", 64), ("artifact_identity", 64)):
        if ATTR + key in source:
            value = source[ATTR + key]
            require(isinstance(value, str) and re.fullmatch(f"[0-9a-f]{{{length}}}", value))
            result[ATTR + key] = value
    if ATTR + "stage_summary" in source:
        result.update(stage_attributes(source[ATTR + "stage_summary"]))
    return result


def validated_rows(rows, ref):
    require(isinstance(ref, str) and re.fullmatch("[0-9a-f]{32}", ref))
    require(2 <= len(rows) <= MAX_EVENTS + 2)
    roots = [r for r in rows if r["name"] == "repo_search.request"]
    clients = [r for r in rows if r["name"] == "repo_search.cli"]
    require(len(roots) == len(clients) == 1)
    root, cli = roots[0], clients[0]
    trace = hex_id(root["context"]["trace_id"], 16)
    root_id = hex_id(root["context"]["span_id"], 8)
    cli_id = hex_id(cli["context"]["span_id"], 8)
    require(root["parent_id"] is None and cli["parent_id"] == root["context"]["span_id"])
    cli_start, cli_end = unix_ns(cli["start_time"]), unix_ns(cli["end_time"])
    root_start, root_end = unix_ns(root["start_time"]), unix_ns(root["end_time"])
    seen = set()
    errors = []
    for row in rows:
        ctx = row["context"]
        sid = hex_id(ctx["span_id"], 8)
        require(hex_id(ctx["trace_id"], 16) == trace and sid not in seen)
        seen.add(sid)
        require(root_start <= unix_ns(row["start_time"]) <= unix_ns(row["end_time"]) <= root_end)
        safe_attributes(row, ref)
        if sid not in (root_id, cli_id):
            require(row["name"].removeprefix("repo_search.backend.") in STAGES
                    and row["name"].startswith("repo_search.backend.")
                    and row["parent_id"] == cli["context"]["span_id"])
            require(cli_start <= unix_ns(row["start_time"]) <= unix_ns(row["end_time"]) <= cli_end)
            outcome = row["attributes"].get(ATTR + "outcome")
            require(outcome in ("OK", "ERROR"))
            require((row["status"]["status_code"] == "ERROR") == (outcome == "ERROR"))
            if outcome == "ERROR":
                errors.append(row)
    errors.sort(key=lambda r: (r["start_time"], r["context"]["span_id"]))
    return trace, [root, cli, *errors[:MAX_ERRORS]]


def put_attribute(span, key, value):
    attr = span.attributes.add(key=key)
    if type(value) is int:
        attr.value.int_value = value
    else:
        attr.value.string_value = value


def build_request(rows, ref):
    trace, selected = validated_rows(rows, ref)
    request = ExportTraceServiceRequest()
    resource = request.resource_spans.add()
    put_attribute(resource.resource, "service.name", SERVICE)
    scope = resource.scope_spans.add()
    scope.scope.name = "theseus.repo-search.compact.v1"
    for row in selected:
        span = scope.spans.add(
            trace_id=trace, span_id=hex_id(row["context"]["span_id"], 8),
            parent_span_id=hex_id(row["parent_id"], 8) if row["parent_id"] else b"",
            name=row["name"], kind=1, start_time_unix_nano=unix_ns(row["start_time"]),
            end_time_unix_nano=unix_ns(row["end_time"]))
        attrs = safe_attributes(row, ref)
        if row is selected[0]:
            attrs.update({ATTR + "export.observed_spans": len(rows),
                          ATTR + "export.omitted_spans": len(rows)-len(selected)})
        for key, value in sorted(attrs.items()):
            put_attribute(span, key, value)
        if row["status"]["status_code"] == "ERROR":
            span.status.code = 2
    require(request.ByteSize() <= MAX_BYTES)
    return request, {"trace_id": trace.hex(), "request_ref": ref,
                     "observed_spans": len(rows), "exported_spans": len(selected),
                     "omitted_spans": len(rows)-len(selected), "bytes": request.ByteSize()}
