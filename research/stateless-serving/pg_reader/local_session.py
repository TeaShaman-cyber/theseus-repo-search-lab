"""Bounded request-local connections for the local physical PostgreSQL reader."""
from __future__ import annotations

import time
from contextlib import ExitStack, contextmanager
from threading import BoundedSemaphore, Lock
from typing import Any

from psycopg import Connection
from psycopg.pq import TransactionStatus

from theseus_repo_search.errors import RepoSearchError

from .observations import active_deadline

Lease = tuple[Connection[Any], ExitStack]


def _idle(conn: Connection[Any]) -> bool:
    return not conn.closed and conn.autocommit and conn.info.transaction_status == TransactionStatus.IDLE


def _discard(entry: Lease) -> None:
    conn, owner = entry
    # Close before unwinding the underlying connection context: a dirty
    # transaction must never be committed by normal context-manager exit.
    try:
        conn.close()
    finally:
        owner.close()


@contextmanager
def local_read_session(connect, *, workers: int):
    """Reuse only idle connections; never reuse a transaction or cross requests."""
    if type(workers) is not int or not 1 <= workers <= 2:
        raise ValueError("local session workers must be 1..2")
    idle: list[Lease] = []
    lock = Lock()
    slots = BoundedSemaphore(workers)
    closed = False

    @contextmanager
    def borrow(item):
        deadline = active_deadline()
        if deadline is not None and int(deadline - time.monotonic()) < 2:
            raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "Connection budget exhausted",
                                  transport_class="DEADLINE")
        if not slots.acquire(blocking=False):
            raise RepoSearchError("BLOCKED_QUERY_PROFILE", "local read connection bound exceeded")
        entry = None
        try:
            with lock:
                if closed:
                    raise RepoSearchError("BLOCKED_QUERY_PROFILE", "local read session closed")
                if idle:
                    entry = idle.pop()
            if entry is None:
                with ExitStack() as lease:
                    conn = lease.enter_context(connect(item))
                    entry = (conn, lease.pop_all())
            conn, _ = entry
            if not _idle(conn):
                error = RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "local read connection not idle",
                                        transport_class="CONNECTION_LOST")
                error.failure_stage = "CONNECT"
                raise error
            yield conn
            if not _idle(conn):
                raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "local read transaction not closed")
            with lock:
                if not closed:
                    idle.append(entry)
                    entry = None
        finally:
            try:
                if entry is not None:
                    _discard(entry)
            finally:
                slots.release()

    try:
        yield borrow
    finally:
        with lock:
            closed = True
            pending = tuple(idle)
            idle.clear()
        with ExitStack() as cleanup:
            for entry in pending:
                cleanup.callback(_discard, entry)
