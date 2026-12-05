from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager

from .lexical_observations import observe_phase


class RepoSearchError(RuntimeError):
    def __init__(self, code: str, message: str, *,
                 transport_class: str | None = None, http_status: int | None = None):
        super().__init__(message)
        self.code = code
        self.transport_class = transport_class
        self.http_status = http_status
        self.failure_stage: str | None = None
        self.stage_elapsed_ms: int | None = None


@contextmanager
def transport_phase(stage: str) -> Iterator[None]:
    """Record the innermost observed phase of an existing transport error."""
    started = time.monotonic_ns()
    try:
        with observe_phase(stage):
            yield
    except RepoSearchError as exc:
        if exc.transport_class is not None and exc.failure_stage is None:
            exc.failure_stage = stage
            exc.stage_elapsed_ms = (time.monotonic_ns() - started) // 1_000_000
        raise
