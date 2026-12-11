"""Request-local, bounded PostgreSQL read attempts; no query or error text."""
from __future__ import annotations

import re
import time
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from psycopg import Error

from theseus_repo_search.errors import RepoSearchError

RETRYABLE = frozenset({"TIMEOUT", "CONNECTION_LOST"})
MAX_ROWS = 160
READ_BUDGET_SECONDS = 22
RETRY_MIN_REMAINING_SECONDS = 4
_current: ContextVar[PostgresCapture | None] = ContextVar("postgres_observations", default=None)
_deadline: ContextVar[float | None] = ContextVar("postgres_read_deadline", default=None)


def pg_failure(exc: Error, stage: str) -> RepoSearchError:
    from psycopg.errors import ConnectionTimeout

    state = exc.sqlstate
    if isinstance(exc, ConnectionTimeout) or state == "25P04":
        kind = "TIMEOUT"
    elif state == "57014":
        # Cancellation and statement timeout share SQLSTATE; never export the message.
        kind = "TIMEOUT" if "statement timeout" in str(exc).lower() else "CANCELED"
    elif state in ("08003", "08006", "57P01", "57P02", "57P03"):
        kind = "CONNECTION_LOST"
    elif state in ("08000", "08001", "08004", "08007", "08P01"):
        kind = "CONNECTION"
    elif state == "42501" or (state and state.startswith("28")):
        kind = "AUTH"
    else:
        kind = "SQL_ERROR" if state else "CONNECTION_UNKNOWN"
    error = RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "PostgreSQL read unavailable",
                            transport_class=kind)
    error.failure_stage = stage
    return error


def error_class(exc: RepoSearchError) -> str:
    if exc.code.startswith("BLOCKED"):
        return "INTEGRITY" if exc.code == "BLOCKED_PROJECTION_INTEGRITY" else "BLOCKED"
    return exc.transport_class if exc.transport_class in (
        "TIMEOUT", "CANCELED", "CONNECTION_LOST", "CONNECTION", "AUTH",
        "SQL_ERROR", "CONNECTION_UNKNOWN", "DEADLINE", "SHARD_CIRCUIT_OPEN", "GATEWAY_CIRCUIT_OPEN",
        "SHARD_PRESSURE_VETO", "SHARD_PRESSURE_SCOPED_ONLY", "SHARD_PRESSURE_UNKNOWN",
    ) else "UNAVAILABLE"


class ReadBudget:
    """One retry per known physical shard, bounded scheduling and no write retries."""
    def __init__(self, *, clock=time.monotonic, start=None):
        self.clock = clock
        self.deadline = (clock() if start is None else start) + READ_BUDGET_SECONDS
        self.lock = Lock()
        self.retried: set[str] = set()
        self.blocked: set[str] = set()
        self.retrying: set[str] = set()

    def skip_reason(self, shard):
        with self.lock:
            if self.clock() >= self.deadline:
                return "DEADLINE"
            if "gateway" in self.blocked:
                return "GATEWAY_CIRCUIT_OPEN"
            if shard in self.blocked:
                return "SHARD_CIRCUIT_OPEN"
        return None

    def may_start(self, shard):
        return self.skip_reason(shard) is None

    def claim_retry(self, shard, exc):
        with self.lock:
            if (not (shard == "gateway" or re.fullmatch(r"shard-[0-9]{2}", shard))
                    or error_class(exc) not in RETRYABLE
                    or shard in self.retried or shard in self.blocked or "gateway" in self.blocked
                    or self.deadline - self.clock() < RETRY_MIN_REMAINING_SECONDS):
                return False
            self.retried.add(shard)
            self.retrying.add(shard)
            return True

    def retry_succeeded(self, shard):
        with self.lock:
            self.retrying.discard(shard)

    def terminal_failure(self, shard, exc, attempt):
        # A query timeout can be corpus-specific. Do not mark the other corpora down.
        # A connection loss during an FDW read is not proof of a physical outage;
        # use request-local load shedding and report that decision, not a diagnosis.
        with self.lock:
            if attempt == 2:
                self.retrying.discard(shard)
            if ((shard == "gateway" or re.fullmatch(r"shard-[0-9]{2}", shard))
                    and shard not in self.retrying
                    and error_class(exc) in ("CONNECTION", "CONNECTION_LOST")
                    and (shard == "gateway" or exc.failure_stage != "CONNECT")):
                self.blocked.add(shard)


class PostgresCapture:
    def __init__(self, start_ns=None):
        self.start_ns = time.monotonic_ns() if start_ns is None else start_ns
        self.budget = ReadBudget(start=self.start_ns / 1e9)
        self.lock = Lock()
        self.rows = []
        self.started = self.retries = self.skipped = 0

    def add(self, shard, item, generation, attempt, stage, started, exc=None, *, skipped=False, connection_scope="unknown"):
        end = time.monotonic_ns()
        row = {"shard_id": shard, "source_id": item.source_id if item else None,
               "generation_id": generation, "artifact_identity": item.artifact_identity if item else None,
               "attempt": attempt, "stage": stage, "connection_scope": connection_scope,
               "start_offset_ns": max(0, started-self.start_ns),
               "end_offset_ns": max(0, end-self.start_ns),
               "outcome": "SKIPPED" if skipped else "ERROR" if exc else "OK",
               "error_class": error_class(exc) if exc else "NONE"}
        with self.lock:
            self.started += int(not skipped)
            self.retries += int(attempt == 2 and not skipped)
            self.skipped += int(skipped)
            if len(self.rows) < MAX_ROWS:
                self.rows.append(row)
            elif row["outcome"] != "OK" or attempt == 2:
                for index in range(len(self.rows)-1, -1, -1):
                    old = self.rows[index]
                    if old["outcome"] == "OK" and old["attempt"] == 1:
                        self.rows[index] = row
                        break

    def receipt(self):
        with self.lock:
            total = self.started + self.skipped
            return {"schema": "theseus.postgres-observations.v1",
                    "status": "TRUNCATED" if total > len(self.rows) else "COMPLETE" if total else "NOT_OBSERVED",
                    "started": self.started, "retry_count": self.retries, "skipped": self.skipped,
                    "attempts": sorted(self.rows, key=lambda r: r["start_offset_ns"])}


@contextmanager
def capture_postgres(start_ns=None):
    capture = PostgresCapture(start_ns)
    token = _current.set(capture)
    try:
        yield capture
    finally:
        _current.reset(token)


def active_postgres():
    return _current.get()


@contextmanager
def read_deadline(deadline):
    token = _deadline.set(deadline)
    try:
        yield
    finally:
        _deadline.reset(token)


def active_deadline():
    return _deadline.get()
