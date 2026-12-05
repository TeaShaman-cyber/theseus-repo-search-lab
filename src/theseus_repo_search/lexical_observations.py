"""Bounded request-local observations, with no query or response content."""
from __future__ import annotations

import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from typing import Any

_capture: ContextVar[LexicalCapture | None] = ContextVar("lexical_capture", default=None)
_attempt: ContextVar[dict[str, Any] | None] = ContextVar("lexical_attempt", default=None)
_phase: ContextVar[str | None] = ContextVar("lexical_phase", default=None)
PHASES = frozenset({"CONNECT_IDENTITY", "PROVENANCE", "EXACT_LOOKUP", "FTS_MATCH_RANK", "BIND_HITS"})


def capture_window_open(window: str | None, now: float) -> bool:
    """Trusted operator window, never a caller-provided telemetry setting."""
    if window is None or not re.fullmatch(r"[0-9]{1,12}:[0-9]{1,12}", window):
        return False
    start, end = map(int, window.split(":"))
    return 0 < end - start <= 1800 and start <= now < end


def elapsed(start: int) -> int:
    return (time.monotonic_ns() - start) // 1_000_000


class LexicalCapture:
    def __init__(self, max_attempts: int, max_http: int):
        self.max_attempts = max(0, min(64, max_attempts))
        self.max_http = max(0, min(16, max_http))
        self.lock = threading.Lock()
        self.started = self.active = 0
        self.start = time.monotonic_ns()
        self.rows: list[dict[str, Any]] = []

    @contextmanager
    def attempt(self, source_id: str, identity: str, route: str) -> Iterator[None]:
        with self.lock:
            self.started += 1
            self.active += 1
            row = {"source_id": source_id, "artifact_identity": identity, "route": route,
                   "sequence": self.started, "local_in_flight": self.active,
                   "offset_ms": elapsed(self.start),
                   "phases": [], "http": [], "http_started": 0, "max_http": self.max_http}
            retained = self.started <= self.max_attempts
            if retained:
                self.rows.append(row)
        token = _attempt.set(row if retained else None)
        start = time.monotonic_ns()
        outcome = "ERROR"
        try:
            yield
            outcome = "OK"
        finally:
            row.update(outcome=outcome, elapsed_ms=elapsed(start))
            row.pop("max_http")
            _attempt.reset(token)
            with self.lock:
                self.active -= 1

    def receipt(self) -> dict[str, Any]:
        truncated = self.started > len(self.rows) or any(
            row["http_started"] > len(row["http"]) or row.get("phases_truncated", False)
            for row in self.rows)
        status = "TRUNCATED" if truncated else "COMPLETE" if self.started else "NOT_OBSERVED"
        return {"schema": "theseus.lexical-observations.v1", "status": status,
                "started": self.started, "attempts": self.rows}


@contextmanager
def capture_lexical_attempts(*, max_attempts: int = 64, max_http: int = 16) -> Iterator[LexicalCapture]:
    capture = LexicalCapture(max_attempts, max_http)
    token = _capture.set(capture)
    attempt = _attempt.set(None)
    phase = _phase.set(None)
    try:
        yield capture
    finally:
        _phase.reset(phase)
        _attempt.reset(attempt)
        _capture.reset(token)


def active_capture() -> LexicalCapture | None:
    return _capture.get()


@contextmanager
def observe_phase(stage: str) -> Iterator[None]:
    row = _attempt.get()
    if row is None or stage not in PHASES:
        yield
        return
    token = _phase.set(stage)
    start = time.monotonic_ns()
    outcome = "ERROR"
    try:
        yield
        outcome = "OK"
    finally:
        _phase.reset(token)
        if len(row["phases"]) < 8:
            row["phases"].append({"stage": stage, "outcome": outcome, "elapsed_ms": elapsed(start)})
        else:
            row["phases_truncated"] = True


def statement_result(payload: object) -> dict[str, Any]:
    """Recognize only the single execute + close response envelope."""
    if not isinstance(payload, dict):
        return {}
    results = payload.get("results")
    if not isinstance(results, list) or len(results) != 2:
        return {}
    execute, close = results
    if not isinstance(execute, dict) or execute.get("type") != "ok":
        return {}
    if (not isinstance(close, dict) or close.get("type") != "ok"
            or not isinstance(close.get("response"), dict)
            or close["response"].get("type") != "close"):
        return {}
    response = execute.get("response")
    if not isinstance(response, dict) or response.get("type") != "execute":
        return {}
    result = response.get("result")
    return result if isinstance(result, dict) else {}


def statement_stats(payload: object) -> dict[str, int | float]:
    """Bounded optional observations, not inputs to retrieval decisions."""
    result = statement_result(payload)
    stats: dict[str, int | float] = {}
    duration = result.get("query_duration_ms")
    if (isinstance(duration, (int, float)) and not isinstance(duration, bool)
            and 0 <= duration <= 1_000_000_000_000):
        stats["query_duration_ms"] = duration
    for key in ("rows_read", "rows_written"):
        value = result.get(key)
        if type(value) is int and 0 <= value < 2**64:
            stats[key] = value
    return stats


class HttpObservation:
    def __init__(self, row: dict[str, Any] | None):
        self.row = row

    def boundary(self, name: str):
        return nullcontext() if self.row is None else self._boundary(name)

    @contextmanager
    def _boundary(self, name: str) -> Iterator[None]:
        start = time.monotonic_ns()
        outcome = "ERROR"
        try:
            yield
            outcome = "OK"
        finally:
            assert self.row is not None
            self.row["boundaries"].append({"boundary": name, "outcome": outcome,
                                           "elapsed_ms": elapsed(start)})

    def hrana_stats(self, payload: object) -> None:
        if self.row is not None:
            stats = statement_stats(payload)
            if stats:
                self.row["provider_statement_stats"] = stats

    def transport_error(self, kind: str, status: int | None = None) -> None:
        if self.row is not None:
            self.row["transport_class"] = kind
            if status is not None:
                self.row["http_status"] = status


@contextmanager
def observe_http(timeout: float) -> Iterator[HttpObservation]:
    attempt = _attempt.get()
    if attempt is None:
        yield HttpObservation(None)
        return
    attempt["http_started"] += 1
    if len(attempt["http"]) >= attempt["max_http"]:
        yield HttpObservation(None)
        return
    row: dict[str, Any] = {"sequence": attempt["http_started"], "stage": _phase.get(),
                           "timeout_ms": round(timeout * 1000), "boundaries": []}
    attempt["http"].append(row)
    start = time.monotonic_ns()
    outcome = "ERROR"
    try:
        yield HttpObservation(row)
        outcome = "OK"
    finally:
        row.update(outcome=outcome, elapsed_ms=elapsed(start))
