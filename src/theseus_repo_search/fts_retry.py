"""One bounded retry of the Poincare lexical FTS read, with a small receipt."""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from .errors import RepoSearchError
from .lexical_observations import elapsed

PILOT_SOURCE = "poincare-proof-endpoints"
ADMISSION_BUDGET_SECONDS = 20
SOCKET_TIMEOUT_SECONDS = 5

_T = TypeVar("_T")


@dataclass(frozen=True)
class FtsRetryReceipt:
    source_id: str
    failure_stage: str
    first_transport_class: str
    first_elapsed_ms: int
    second_elapsed_ms: int
    outcome: str
    second_code: str | None = None
    second_transport_class: str | None = None
    second_http_status: int | None = None


class FtsRetry:
    """Request-local, used by the single pilot corpus's one FTS stage.

    The deadline controls admission, not cancellation of an in-flight socket.
    A read timeout does not establish whether the server stopped executing.
    """

    def __init__(self, deadline: float):
        self.deadline = deadline
        self.receipt: FtsRetryReceipt | None = None

    def execute(self, read: Callable[[], _T]) -> _T:
        start = time.monotonic_ns()
        try:
            return read()
        except RepoSearchError as exc:
            if (exc.code != "TURSO_HTTP_ERROR" or exc.transport_class != "TIMEOUT"
                    or exc.http_status is not None or self.receipt is not None
                    or time.monotonic() + SOCKET_TIMEOUT_SECONDS > self.deadline):
                raise
            first_ms = elapsed(start)
        start = time.monotonic_ns()
        try:
            result = read()
        except RepoSearchError as exc:
            self.receipt = FtsRetryReceipt(
                PILOT_SOURCE, "FTS_MATCH_RANK", "TIMEOUT", first_ms, elapsed(start),
                "FAILED", exc.code, exc.transport_class, exc.http_status)
            raise
        self.receipt = FtsRetryReceipt(
            PILOT_SOURCE, "FTS_MATCH_RANK", "TIMEOUT", first_ms, elapsed(start), "RECOVERED")
        return result
