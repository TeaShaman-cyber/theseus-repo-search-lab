"""Optional, bounded query-side timing observations (no external dependencies).

Stderr records are only enabled for an explicitly instrumented invocation.
They carry no argument, result, SQL, credential, or raw exception content.
"""
from __future__ import annotations

import functools
import json
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import ParamSpec, TypeVar

PREFIX = "REPO_SEARCH_STAGE_V1 "
STAGES = frozenset({"turso.connect", "turso.query", "kusto.connect", "kusto.query",
                    "duckdb.query", "graph.cache", "postgres.resolve", "postgres.connect",
                    "postgres.inventory", "postgres.identity", "postgres.query"})
MAX_EVENTS = 512
_lock = threading.Lock()
_count = 0
P = ParamSpec("P")
R = TypeVar("R")


def _emit(row: dict[str, object]) -> None:
    global _count
    with _lock:
        if _count > MAX_EVENTS:
            return
        if _count == MAX_EVENTS:
            row = {"stage": "truncated"}
        _count += 1
        try:
            sys.stderr.write(PREFIX + json.dumps(row, separators=(",", ":")) + "\n")
            sys.stderr.flush()
        except (OSError, ValueError):
            # Observability must not change retrieval results or failures.
            pass


@contextmanager
def observe(stage: str) -> Iterator[None]:
    if stage not in STAGES:
        raise ValueError("unknown query stage")
    if os.environ.get("REPO_SEARCH_STAGE_EVENTS") != "1":
        yield
        return
    start_unix, start_mono = time.time_ns(), time.monotonic_ns()
    outcome = "ERROR"
    try:
        yield
        outcome = "OK"
    finally:
        _emit({"stage": stage, "start_unix_ns": start_unix,
               "duration_ns": time.monotonic_ns() - start_mono, "outcome": outcome})


def measured(stage: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            with observe(stage):
                return func(*args, **kwargs)
        return wrapper
    return decorate
