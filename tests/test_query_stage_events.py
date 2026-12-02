"""Opt-in bounded stage timings without query or credential data."""
import io
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from unittest.mock import patch

from theseus_repo_search import query_stage_events as events


class StageEventTests(unittest.TestCase):
    def setUp(self):
        self.counter = patch.object(events, "_count", 0)
        self.counter.start()
        self.addCleanup(self.counter.stop)

    def test_disabled_has_no_output_or_behavior_change(self):
        @events.measured("turso.query")
        def fetch(query):
            return query
        with patch.dict(os.environ, {}, clear=True), redirect_stderr(io.StringIO()) as out:
            self.assertEqual(fetch("PRIVATE"), "PRIVATE")
        self.assertEqual(out.getvalue(), "")

    def test_success_and_failure_preserve_result_and_exception(self):
        @events.measured("duckdb.query")
        def execute(fail):
            if fail:
                raise ValueError("PRIVATE_SQL")
            return ["PRIVATE_ROW"]
        with patch.dict(os.environ, {"REPO_SEARCH_STAGE_EVENTS": "1"}), redirect_stderr(io.StringIO()) as out:
            self.assertEqual(execute(False), ["PRIVATE_ROW"])
            with self.assertRaisesRegex(ValueError, "PRIVATE_SQL"):
                execute(True)
        rows = [json.loads(line.removeprefix(events.PREFIX)) for line in out.getvalue().splitlines()]
        self.assertEqual([r["outcome"] for r in rows], ["OK", "ERROR"])
        for row in rows:
            self.assertEqual(set(row), {"stage", "start_unix_ns", "duration_ns", "outcome"})
            self.assertEqual(row["stage"], "duckdb.query")
            self.assertGreater(row["start_unix_ns"], 0)
            self.assertGreaterEqual(row["duration_ns"], 0)
        self.assertNotIn("PRIVATE", out.getvalue())

    def test_concurrent_events_bounded_and_truncation_visible(self):
        @events.measured("turso.query")
        def fetch(x):
            return x
        with (patch.dict(os.environ, {"REPO_SEARCH_STAGE_EVENTS": "1"}),
              patch.object(events, "MAX_EVENTS", 4), redirect_stderr(io.StringIO()) as out,
              ThreadPoolExecutor(max_workers=4) as pool):
            self.assertEqual(list(pool.map(fetch, range(16))), list(range(16)))
        rows = [json.loads(line.removeprefix(events.PREFIX)) for line in out.getvalue().splitlines()]
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[-1], {"stage": "truncated"})
        self.assertEqual(sum(r["stage"] == "turso.query" for r in rows), 4)

    def test_broken_sink_does_not_change_success_or_failure(self):
        @events.measured("kusto.query")
        def fetch(fail):
            if fail:
                raise ValueError("original")
            return 42
        with patch.dict(os.environ, {"REPO_SEARCH_STAGE_EVENTS": "1"}), patch("sys.stderr.write", side_effect=OSError):
            self.assertEqual(fetch(False), 42)
            with self.assertRaisesRegex(ValueError, "original"):
                fetch(True)
