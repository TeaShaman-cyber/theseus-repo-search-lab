"""Local read-only CLI bridge and private operational evidence journal.

Request summaries contain no query, source text, raw error, or feedback notes.
This is outer request instrumentation, not measured backend subspans.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import time
import uuid
from abc import ABC, abstractmethod
from collections import Counter
from contextlib import closing, nullcontext
from datetime import UTC, datetime
from pathlib import Path

from stage_bridge import collect_events, stage_summary

OPERATIONS = ("startup", "corpora", "search", "discover", "context")
STATUSES = ("FOUND", "CANDIDATE", "UNKNOWN", "DEGRADED", "BLOCKED", "UNAVAILABLE",
            "ERROR", "NOT_RUN", "VALIDATED", "BLOCKED_IDENTITY")
STARTUP_STATUSES = (*STATUSES, "NOT_CONFIGURED")
FAILURES = ("OFF_TARGET", "NO_HIT", "QUERY_FAILED", "PARTIAL", "WRONG_ROUTE", "OTHER")
OUTCOMES = ("IMPROVED", "REGRESSED", "SAME", "MIXED", "UNKNOWN")
REF = re.compile(r"[0-9a-f]{32}")
DIGEST = re.compile(r"[0-9a-f]{64}")
SOURCE = re.compile(r"[a-z0-9][a-z0-9-]{0,127}")
ERROR_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,79}")


def now():
    return datetime.now(UTC).isoformat()


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text_arg(value):
    require(isinstance(value, str) and 1 <= len(value) <= 512 and value.strip()
            and not value.startswith("-") and "\x00" not in value, "INVALID_QUERY_ARGUMENT")
    return value


def query_args(operation, query=None, source=None, *, mode="discovery", limit=5, depth=1):
    require(operation in OPERATIONS, "UNKNOWN_OPERATION")
    if operation in ("startup", "corpora"):
        require(query is None and source is None, "INVALID_QUERY_ARGUMENT")
        return [operation]
    text_arg(query)
    if source is not None:
        require(isinstance(source, str) and SOURCE.fullmatch(source), "INVALID_SOURCE")
    require(mode in ("discovery", "evidence"), "INVALID_MODE")
    require(type(limit) is int and 1 <= limit <= 10, "INVALID_LIMIT")
    require(type(depth) is int and 0 <= depth <= 3, "INVALID_DEPTH")
    if operation == "context":
        require(source is not None, "SOURCE_REQUIRED")
        return [operation, source, query, "--depth", str(depth), "--max-edges", "50",
                "--token-budget", "4000"]
    args = [operation, query]
    if source is not None:
        args += ["--source", source]
    args += ["--mode", mode]
    if operation == "search":
        args += ["--limit", str(limit)]
    else:
        args += ["--context-limit", "2"]
    return args


def safe_status(value):
    return value if isinstance(value, str) and value in STATUSES else "ERROR"


def count(value):
    return value if type(value) is int and value >= 0 else None


def list_count(value):
    return len(value) if isinstance(value, list) else None


IO_FAILURE_CLASSES = frozenset({
    "TIMEOUT", "DNS", "TLS", "HTTP_DISCONNECTED", "CONNECTION_REFUSED",
    "CONNECTION_RESET", "HTTP_PROTOCOL", "OTHER_IO",
    "CANCELED", "CONNECTION_LOST", "CONNECTION", "AUTH", "SQL_ERROR",
    "CONNECTION_UNKNOWN", "DEADLINE", "SHARD_CIRCUIT_OPEN", "GATEWAY_CIRCUIT_OPEN",
    "SHARD_PRESSURE_VETO", "SHARD_PRESSURE_SCOPED_ONLY", "SHARD_PRESSURE_UNKNOWN",
})


def expected_http_class(status):
    if status in (401, 403):
        return "HTTP_AUTH"
    if status == 429:
        return "HTTP_RATE_LIMIT"
    if status >= 500:
        return "HTTP_SERVER"
    return "HTTP_OTHER"


FAILURE_STAGES = frozenset({
    "CONNECT_IDENTITY", "PROVENANCE", "EXACT_LOOKUP", "FTS_MATCH_RANK", "BIND_HITS",
    "CONNECT", "QUERY", "INVENTORY", "PIN", "ADMISSION",
})


def stage_failure_metadata(row, elapsed):
    stage, duration = row.get("failure_stage"), row.get("stage_elapsed_ms")
    if (isinstance(stage, str) and stage in FAILURE_STAGES
            and type(duration) is int and 0 <= duration <= elapsed):
        return {"failure_stage": stage, "stage_elapsed_ms": duration}
    return {}


def transport_metadata(row):
    """Allow only internally defined classifications and bounded measurements."""
    kind, status = row.get("transport_class"), row.get("http_status")
    if not isinstance(kind, str):
        return {}
    if type(status) is int and 100 <= status <= 599:
        if kind != expected_http_class(status):
            return {}
        result = {"transport_class": kind, "http_status": status}
    elif status is None and kind in IO_FAILURE_CLASSES:
        result = {"transport_class": kind}
    else:
        return {}
    elapsed = row.get("elapsed_ms")
    if type(elapsed) is int and 0 <= elapsed <= 1_000_000_000:
        result["elapsed_ms"] = elapsed
        result.update(stage_failure_metadata(row, elapsed))
    return result


def failure_rows(value):
    if not isinstance(value, list):
        return []
    return [{"source_id": row["source_id"], "code": row["code"], **transport_metadata(row)}
            for row in value if isinstance(row, dict)
            and isinstance(row.get("source_id"), str) and SOURCE.fullmatch(row["source_id"])
            and isinstance(row.get("code"), str) and ERROR_CODE.fullmatch(row["code"])]


def retry_metadata(value):
    """Retain only the bounded pilot receipt, never arbitrary backend text."""
    if not isinstance(value, dict):
        return {}
    if (value.get("source_id") != "poincare-proof-endpoints"
            or value.get("failure_stage") != "FTS_MATCH_RANK"
            or value.get("first_transport_class") != "TIMEOUT"
            or value.get("outcome") not in ("RECOVERED", "FAILED")):
        return {}
    first, second = value.get("first_elapsed_ms"), value.get("second_elapsed_ms")
    if not all(type(n) is int and 0 <= n <= 1_000_000_000 for n in (first, second)):
        return {}
    code, kind, status = (value.get(k) for k in ("second_code", "second_transport_class", "second_http_status"))
    if value["outcome"] == "RECOVERED":
        if any(x is not None for x in (code, kind, status)):
            return {}
    elif (not isinstance(code, str) or not ERROR_CODE.fullmatch(code)
          or ((kind is not None or status is not None) and not transport_metadata({"transport_class": kind, "http_status": status}))):
        return {}
    return {"lexical_retry": {key: value.get(key) for key in (
        "source_id", "failure_stage", "first_transport_class", "first_elapsed_ms",
        "second_elapsed_ms", "outcome", "second_code", "second_transport_class", "second_http_status")}}


def postgres_retry_metadata(result):
    retries, status = result.get("postgres_retry_count"), result.get("postgres_observations_status")
    if type(retries) is int and 0 <= retries <= 100 and status in ("COMPLETE", "TRUNCATED", "NOT_OBSERVED"):
        return {"postgres_retry_count": retries, "postgres_observations_status": status}
    return {}


def pressure_admission_reason(payload):
    kind = payload.get("transport_class")
    if (payload.get("status") == "UNAVAILABLE" and payload.get("code") == "UNAVAILABLE_POSTGRES_CORPUS"
            and isinstance(kind, str) and kind in ("SHARD_PRESSURE_VETO", "SHARD_PRESSURE_SCOPED_ONLY",
                                                   "SHARD_PRESSURE_UNKNOWN")):
        return kind
    return None


def summarize(operation, result):
    nested = result.get("discovery")
    payload = nested if isinstance(nested, dict) else result
    catalog = result.get("catalog")
    digest = payload.get("catalog_sha256")
    if isinstance(catalog, dict):
        digest = catalog.get("sha256")
    status = result.get("status", catalog.get("status") if isinstance(catalog, dict) else None)
    contexts = result.get("contexts")
    scope = payload.get("source_filter", payload.get("source_id"))
    identity = payload.get("artifact_identity")
    admission = pressure_admission_reason(payload)
    return {"operation": operation,
            **({"admission_reason": admission} if admission is not None else {}),
            "status": "NOT_CONFIGURED" if operation == "startup" and status == "NOT_CONFIGURED" else safe_status(status),
            "source_id": scope if isinstance(scope, str) and SOURCE.fullmatch(scope) else None,
            "artifact_identity": identity if isinstance(identity, str) and DIGEST.fullmatch(identity) else None,
            **retry_metadata(payload.get("lexical_retry")),
            **postgres_retry_metadata(result),
            "lexical_failures": failure_rows(payload.get("unavailable")),
            "graph_failures": failure_rows(payload.get("graph_unavailable")),
            "catalog_sha256": digest if isinstance(digest, str) and DIGEST.fullmatch(digest) else None,
            "lexical_status": safe_status(payload.get("lexical_status")) if "lexical_status" in payload else None,
            "graph_status": safe_status(payload.get("graph_status")) if "graph_status" in payload else None,
            "searched_corpora": count(payload.get("searched_corpora")),
            "unavailable_corpora": count(payload.get("unavailable_corpora")),
            "hits": list_count(payload.get("hits")),
            "graph_seeds": count(payload.get("graph_seeds")),
            "unbound_hits": count(result.get("unbound_hits")),
            "omitted_exact": list_count(result.get("omitted_exact")),
            "context_statuses": dict(Counter(safe_status(c.get("status")) for c in contexts
                                            if isinstance(c, dict))) if isinstance(contexts, list) else {},
            "omitted_chunks": list_count(result.get("omitted_chunks"))}


class FeedbackJournal(ABC):
    """Shared immutable feedback record and reference contract."""

    @abstractmethod
    def get(self, table, ref):
        """Read an exact record or return None."""

    @abstractmethod
    def put(self, table, ref, record):
        """Insert or independently verify an identical existing record."""

    def feedback(self, baseline, followup, failure, outcome, notes):
        require(failure in FAILURES and outcome in OUTCOMES, "INVALID_FEEDBACK_CLASS")
        require(notes is None or isinstance(notes, str) and 1 <= len(notes) <= 4000, "INVALID_NOTES")
        require(self.get("requests", baseline) is not None, "UNKNOWN_BASELINE_REQUEST")
        if followup is not None:
            require(self.get("requests", followup) is not None, "UNKNOWN_RESULT_REQUEST")
        record = {"schema": "theseus.repo-search.feedback.v0",
                  "baseline_request_ref": baseline, "result_request_ref": followup,
                  "failure_class": failure, "outcome": outcome, "notes": notes}
        ref = hashlib.sha256(encode(record).encode()).hexdigest()[:32]
        status = self.put("feedback", ref, {**record, "feedback_ref": ref, "received_at": now()})
        return {"feedback_ref": ref, "status": status}


class Journal(FeedbackJournal):
    """Single local OS principal, explicit private notes, immutable insert/readback."""

    def __init__(self, path):
        self.path = Path(path)
        require(self.path.is_absolute() and self.path.name == "events.sqlite",
                "FIXED_ABSOLUTE_JOURNAL_FILENAME_REQUIRED")
        root = self.path.parent
        require(root.resolve() == root, "CANONICAL_JOURNAL_DIRECTORY_REQUIRED")
        require(root.is_dir() and not root.is_symlink() and root.stat().st_uid == os.getuid()
                and stat.S_IMODE(root.stat().st_mode) & 0o077 == 0, "PRIVATE_JOURNAL_DIRECTORY_REQUIRED")
        if not self.path.exists():
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        require(not self.path.is_symlink() and self.path.is_file()
                and self.path.stat().st_uid == os.getuid()
                and stat.S_IMODE(self.path.stat().st_mode) & 0o077 == 0, "PRIVATE_JOURNAL_FILE_REQUIRED")
        with closing(self._connect()) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS requests (ref TEXT PRIMARY KEY, record TEXT NOT NULL)")
            conn.execute("CREATE TABLE IF NOT EXISTS feedback (ref TEXT PRIMARY KEY, record TEXT NOT NULL)")

    def _connect(self):
        # The path is a canonical, owner-only, absolute filename; as_uri encodes
        # literal filename characters, and mode=rw never creates a replacement.
        # Neither the database path nor SQLite URI options come from MCP tools.
        return sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)

    def get(self, table, ref):
        require(table in ("requests", "feedback"), "INVALID_TABLE")
        require(isinstance(ref, str) and REF.fullmatch(ref), "INVALID_REF")
        with closing(self._connect()) as conn:
            row = conn.execute(f"SELECT record FROM {table} WHERE ref=?", (ref,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, table, ref, record):
        require(table in ("requests", "feedback"), "INVALID_TABLE")
        require(isinstance(ref, str) and REF.fullmatch(ref), "INVALID_REF")
        with closing(self._connect()) as conn, conn:
            inserted = conn.execute(f"INSERT INTO {table}(ref, record) VALUES (?,?) ON CONFLICT(ref) DO NOTHING",
                                    (ref, encode(record))).rowcount
            row = conn.execute(f"SELECT record FROM {table} WHERE ref=?", (ref,)).fetchone()
            observed = json.loads(row[0]) if row else None
            expected = {k: v for k, v in record.items() if k != "received_at"}
            require(observed is not None and {k: v for k, v in observed.items() if k != "received_at"} == expected,
                    "JOURNAL_READBACK_MISMATCH")
        return "RECORDED" if inserted else "UNCHANGED"

    def review(self, limit):
        require(type(limit) is int and 1 <= limit <= 100, "INVALID_REVIEW_LIMIT")
        with closing(self._connect()) as conn:
            requests = conn.execute(
                "SELECT record FROM requests WHERE json_extract(record,'$.status') IN "
                "('UNKNOWN','DEGRADED','BLOCKED','UNAVAILABLE','ERROR','BLOCKED_IDENTITY') "
                "OR json_type(record,'$.lexical_retry') = 'object' "
                "OR json_extract(record,'$.postgres_retry_count') > 0 "
                "ORDER BY json_extract(record,'$.received_at') DESC, ref LIMIT ?", (limit,)).fetchall()
            feedback = conn.execute(
                "SELECT record FROM feedback ORDER BY json_extract(record,'$.received_at') DESC, ref LIMIT ?",
                (limit,)).fetchall()
        return {"problem_requests": [{k: v for k, v in json.loads(row[0]).items() if k not in ("lexical_observations", "postgres_observations")}
                                     for row in requests],
                "feedback": [{k: v for k, v in json.loads(row[0]).items() if k != "notes"} for row in feedback],
                "limit_per_collection": limit}



def decode_cli(completed, operation, diagnostic):
    if completed.returncode:
        # Preserve a typed failure, never raw messages/stderr.
        try:
            require(len(diagnostic) <= 64_000, "ERROR_OUTPUT_LIMIT")
            error = json.loads(diagnostic)
            status, code = error["status"], error["code"]
            require(status in ("UNAVAILABLE", "BLOCKED", "DEGRADED", "ERROR")
                    and isinstance(code, str)
                    and ERROR_CODE.fullmatch(code), "INVALID_ERROR")
        except (ValueError, KeyError, TypeError):
            return {"status": "ERROR", "code": "CLI_FAILED"}, "CLI_ERROR"
        admission = pressure_admission_reason(error)
        return {"status": status, "code": code,
                **({"transport_class": admission} if admission is not None else {})}, "CLI_ERROR"
    try:
        if len(completed.stdout) > 2_000_000:
            raise ValueError("OUTPUT_LIMIT")
        payload = json.loads(completed.stdout)
        require(isinstance(payload, dict), "INVALID_CLI_RESULT")
        observed = payload.get("catalog", {}).get("status") if operation == "startup" else payload.get("status")
        allowed = STARTUP_STATUSES if operation == "startup" else STATUSES
        require(isinstance(observed, str) and observed in allowed, "INVALID_CLI_STATUS")
    except (ValueError, UnicodeError, AttributeError):
        return {"status": "ERROR", "code": "INVALID_CLI_RESULT"}, "CLI_RESULT"
    return payload, "none"



class Gateway:
    def __init__(self, journal, cli, revision, tracer=None, *, revision_probe=None):
        self.journal, self.cli, self.revision = journal, cli, revision
        self.tracer = tracer
        self.revision_probe = revision_probe

    def span(self, name, attributes):
        if self.tracer is None:
            return nullcontext(None)
        return self.tracer.start_as_current_span(name, attributes=attributes,
                                                record_exception=False, set_status_on_exception=False)

    def _revision_matches(self):
        return self.revision_probe is None or self.revision_probe() == self.revision

    def _execute(self, args):
        failure: tuple[dict[str, str], str, list[dict[str, object]], str] = ({"status": "UNAVAILABLE", "code": "CLI_REVISION_UNVERIFIED"},
                   "CLI_RESULT", [], "NOT_OBSERVED")
        if not self._revision_matches():
            return failure
        result = self._execute_unchecked(args)
        if not self._revision_matches():
            return failure
        return result

    def _execute_unchecked(self, args):
        enabled = args[0] in ("search", "discover", "context")
        env = dict(os.environ)
        env.pop("REPO_SEARCH_STAGE_EVENTS", None)
        if enabled:
            env["REPO_SEARCH_STAGE_EVENTS"] = "1"
        lower = time.time_ns()
        try:
            completed = subprocess.run([str(self.cli), "query", *args], capture_output=True,
                                       timeout=120, check=False, env=env)
        except subprocess.TimeoutExpired as exc:
            events, status, _ = collect_events(exc.stderr or b"", lower, time.time_ns(), interrupted=True) if enabled else ([], "NOT_REQUESTED", b"")
            return {"status": "UNAVAILABLE", "code": "CLI_TIMEOUT"}, "TIMEOUT", events, status
        except OSError:
            status = "NOT_OBSERVED" if enabled else "NOT_REQUESTED"
            return {"status": "UNAVAILABLE", "code": "CLI_EXECUTION_ERROR"}, "EXECUTION_ERROR", [], status
        events, status, diagnostic = collect_events(completed.stderr, lower, time.time_ns()) if enabled else ([], "NOT_REQUESTED", completed.stderr)
        result, failure = decode_cli(completed, args[0], diagnostic)
        return result, failure, events, status

    def export_stages(self, events, attrs):
        if self.tracer is None:
            return
        from opentelemetry.trace import Status, StatusCode
        for event in events:
            span = self.tracer.start_span(
                "repo_search.backend." + event["stage"],
                attributes={**attrs, "repo_search.outcome": event["outcome"]},
                start_time=event["start_unix_ns"])
            if event["outcome"] == "ERROR":
                span.set_status(Status(StatusCode.ERROR))
            span.end(end_time=event["start_unix_ns"] + event["duration_ns"])

    def query(self, operation, query=None, source=None, **options):
        args = query_args(operation, query, source, **options)
        ref = uuid.uuid4().hex
        started = time.monotonic()
        attrs = {"repo_search.request_ref": ref, "repo_search.operation": operation,
                 "repo_search.cli_revision": self.revision}
        with self.span("repo_search.request", attrs) as root:
            with self.span("repo_search.cli", attrs) as child:
                result, failure, events, stage_status = self._execute(args)
                self.export_stages(events, attrs)
                if child is not None:
                    child.set_attribute("repo_search.failure_layer", failure)
            record = {"schema": "theseus.repo-search.request-summary.v0", "request_ref": ref,
                      "received_at": now(), "cli_revision": self.revision,
                      "elapsed_ms": round((time.monotonic() - started)*1000),
                      "failure_layer": failure, "stage_status": stage_status,
                      "stage_summary": stage_summary(events), **summarize(operation, result)}
            if root is not None:
                record["trace_id"] = format(root.get_span_context().trace_id, "032x")
                for key, value in record.items():
                    if value is not None and type(value) in (str, int):
                        root.set_attribute("repo_search." + key, value)
                for key in ("lexical_failures", "graph_failures"):
                    root.set_attribute("repo_search." + key, encode(record[key]))
                root.set_attribute("repo_search.context_statuses", encode(record["context_statuses"]))
                root.set_attribute("repo_search.stage_summary", encode(record["stage_summary"]))
            try:
                self.journal.put("requests", ref, record)
            except (sqlite3.Error, OSError, ValueError):
                trace_status = "UNAVAILABLE"
            else:
                trace_status = "RECORDED"
            if root is not None:
                root.set_attribute("repo_search.journal_status", trace_status)
        return {"request_ref": ref, "trace_status": trace_status, "result": result}
