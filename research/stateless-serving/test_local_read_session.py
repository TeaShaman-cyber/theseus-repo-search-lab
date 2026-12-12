"""One bounded local connection session per federated request."""
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

from pg_reader.observations import read_deadline

from theseus_repo_search.errors import RepoSearchError


class LocalReadSessionTests(unittest.TestCase):
    def setUp(self):
        self.opened = []
        self.closed = []

    @contextmanager
    def connect(self, _):
        conn = Mock(autocommit=True, closed=False)
        conn.info.transaction_status = SimpleNamespace(name="IDLE")
        self.opened.append(conn)
        try:
            yield conn
        finally:
            self.closed.append(conn)

    def test_reuses_two_connections_not_one_per_corpus(self):
        from pg_reader.local_session import local_read_session

        barrier = threading.Barrier(2)
        def worker(connect):
            result = []
            for _ in range(3):
                with connect(None) as conn:
                    result.append(conn)
                    barrier.wait(timeout=3)
            return result
        with local_read_session(self.connect, workers=2) as connect:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(worker, [connect, connect]))
            self.assertEqual(len(self.opened), 2)
            self.assertFalse(self.closed)
            self.assertEqual(set(results[0] + results[1]), set(self.opened))
        self.assertCountEqual(self.opened, self.closed)

    def test_error_discards_session_and_new_read_is_fresh(self):
        from pg_reader.local_session import local_read_session

        with local_read_session(self.connect, workers=2) as connect:
            with self.assertRaisesRegex(ValueError, "fixture"), connect(None) as first:
                raise ValueError("fixture")
            self.assertEqual(self.closed, [first])
            with connect(None) as second:
                self.assertIsNot(first, second)
        self.assertCountEqual(self.opened, self.closed)

    def test_dirty_transaction_is_not_returned_as_success(self):
        from pg_reader.local_session import local_read_session

        with local_read_session(self.connect, workers=2) as connect:
            with self.assertRaises(RepoSearchError), connect(None) as conn:
                conn.info.transaction_status = SimpleNamespace(name="INTRANS")
            conn.close.assert_called_once()
            self.assertEqual(self.closed, [conn])

    def test_deadline_and_scope_enforced_for_reused_connection(self):
        from pg_reader.local_session import local_read_session

        with local_read_session(self.connect, workers=1) as connect:
            with connect(None):
                pass
            with read_deadline(time.monotonic() + 0.5), self.assertRaises(RepoSearchError) as error, connect(None):
                self.fail("expired admission")
            self.assertEqual(error.exception.transport_class, "DEADLINE")
            self.assertEqual(len(self.opened), 1)
        with self.assertRaises(RepoSearchError), connect(None):
            self.fail("closed request scope")

    def test_concurrent_bound_is_explicit(self):
        from pg_reader.local_session import local_read_session

        with local_read_session(self.connect, workers=1) as connect, connect(None):
            with self.assertRaises(RepoSearchError), connect(None):
                self.fail("extra connection")
            self.assertEqual(len(self.opened), 1)
