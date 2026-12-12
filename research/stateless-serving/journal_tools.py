"""Private preview journal tools; reuse the existing gateway record contract."""
import os
import sqlite3
import time
import uuid
from contextlib import nullcontext
from typing import Literal

from adapter import now, summarize
from mcp.types import ToolAnnotations
from pydantic import StrictInt
from server import guarded

from theseus_repo_search.lexical_observations import (
    capture_lexical_attempts,
    capture_window_open,
)

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True,
                        open_world_hint=False)


def record_query(journal, revision, operation, call, *args, sender=None, runtime="prepared-split-preview"):
    from pg_reader.observations import capture_postgres
    from preview_trace import PreviewTrace
    from runtime_reserve import capture_reserve
    trace = PreviewTrace()
    started = time.monotonic()
    enabled = runtime == "federated-preview" and capture_window_open(
        os.environ.get("REPO_SEARCH_LEXICAL_OBSERVATIONS_WINDOW"), time.time())
    with (capture_lexical_attempts() if enabled else nullcontext(None)) as observations, \
            capture_postgres(trace.start_monotonic) as postgres, capture_reserve() as reserve:
        result = call(*args)
    query_end = trace.stamp()
    payload = result if operation != "context" or runtime != "prepared-split-preview" else {
        **result, "status": result["context"].get("status", "UNKNOWN")}
    if operation == "structural-evidence":
        packet = result.get("packet", result)
        shared = packet.get("shared", {}) if isinstance(packet, dict) else {}
        if isinstance(shared, dict):
            payload = {**result, **{key: shared[key] for key in
                ("source_id", "artifact_identity", "catalog_sha256") if key in shared}}
    ref = uuid.uuid4().hex
    record = {"schema": "theseus.repo-search.request-summary.v0", "request_ref":ref,
              "received_at":now(), "cli_revision":revision,
              "elapsed_ms":round((time.monotonic()-started)*1000),
              "failure_layer":"none", "stage_status":"NOT_REQUESTED",
              "stage_summary":{}, **summarize(operation,payload)}
    record.update(reserve)
    if observations is not None:
        record["lexical_observations"] = observations.receipt()
    pg = postgres.receipt()
    if pg["status"] != "NOT_OBSERVED":
        record["postgres_observations"] = pg
        record["postgres_retry_count"] = pg["retry_count"]
    record["trace_id"] = trace.trace_id
    if runtime not in ("prepared-split-preview","federated-preview"):
        raise ValueError("INVALID_RESEARCH_RUNTIME")
    stage = "prepared_query" if runtime == "prepared-split-preview" else "federated_query"
    record[stage+"_ns"] = query_end - trace.start_ns
    record["runtime"] = runtime
    record["research_subset"] = True
    journal_start = trace.stamp()
    try:
        journal.put("requests",ref,record)
    except (ValueError,OSError,sqlite3.Error):
        status = "UNAVAILABLE"
    else:
        status = "RECORDED"
    journal_end = trace.stamp()
    telemetry = trace.export(record,query_end,journal_start,journal_end,status,sender)
    summary = {"postgres_retry_count": pg["retry_count"], "postgres_observations_status": pg["status"]} if pg["status"] != "NOT_OBSERVED" else {}
    return {**result, **summary,"request_ref":ref,"journal_status":status,"trace_id":trace.trace_id,
            "telemetry_status":telemetry}


def register(mcp,journal):
    @mcp.tool(annotations=READ)
    def repo_request_get(request_ref: str) -> dict:
        """Read a private request summary by exact reference."""
        row = guarded(journal.get,"requests",request_ref)
        return {"status":"FOUND" if row else "UNKNOWN","record":row}

    @mcp.tool(annotations=WRITE)
    def repo_feedback(baseline_request_ref: str,
                      failure_class: Literal["OFF_TARGET","NO_HIT","QUERY_FAILED","PARTIAL","WRONG_ROUTE","OTHER"],
                      outcome: Literal["IMPROVED","REGRESSED","SAME","MIXED","UNKNOWN"],
                      result_request_ref: str | None=None, notes: str | None=None) -> dict:
        """Append a retrieval assessment to the Repo Search operational journal.

        Stores the baseline request reference, failure class, outcome, optional
        follow-up request reference and optional notes (1..4000 characters).
        Identical assessments reuse their existing record. Returns a feedback
        reference and write status. Existing records, search ranking and corpus
        data are unchanged.
        """
        return guarded(journal.feedback,baseline_request_ref,result_request_ref,failure_class,outcome,notes)

    @mcp.tool(annotations=READ)
    def repo_feedback_get(feedback_ref: str) -> dict:
        """Read private feedback by exact reference."""
        row = guarded(journal.get,"feedback",feedback_ref)
        return {"status":"FOUND" if row else "UNKNOWN","record":row}

    @mcp.tool(annotations=READ)
    def repo_review(limit: StrictInt=20) -> dict:
        """Review bounded recent failures and feedback, excluding notes."""
        return guarded(journal.review,limit)
