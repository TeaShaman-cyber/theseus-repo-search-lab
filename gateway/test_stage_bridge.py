"""Bounded subprocess observation bridge, including untrusted diagnostic input."""
import json
import runpy
import unittest
from pathlib import Path

from stage_bridge import MAX_EVENTS, PREFIX, STAGES, collect_events, stage_summary


def row(stage="turso.query", start=100, duration=20, outcome="OK", **extra):
    return PREFIX + json.dumps({"stage": stage, "start_unix_ns": start,
                                "duration_ns": duration, "outcome": outcome, **extra}).encode()


class BridgeTests(unittest.TestCase):
    def test_protocol_matches_dependency_free_cli(self):
        module = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                                   "src/theseus_repo_search/query_stage_events.py"))
        self.assertEqual(PREFIX, module["PREFIX"].encode())
        self.assertEqual(STAGES, module["STAGES"])
        self.assertEqual(MAX_EVENTS, module["MAX_EVENTS"])

    def test_exact_events_and_original_error_boundary(self):
        raw = b"\n".join((row(), row("kusto.query", outcome="ERROR"),
                          b'{"status":"UNAVAILABLE","code":"UNAVAILABLE_KUSTO_QUERY"}'))
        events, status, diagnostic = collect_events(raw, 90, 150)
        self.assertEqual(status, "OBSERVED")
        self.assertEqual(json.loads(diagnostic)["status"], "UNAVAILABLE")
        self.assertEqual(stage_summary(events), {
            "turso.query": {"calls": 1, "errors": 0, "duration_ns": 20},
            "kusto.query": {"calls": 1, "errors": 1, "duration_ns": 20},
        })

    def test_rejects_bad_schema_timestamp_and_untrusted_fields(self):
        raw = b"\n".join((row("duckdb.query"), row(stage="PRIVATE"),
                          row(start=89), row(duration=100), row(duration=-1),
                          row(duration=True), row(raw_sql="PRIVATE"), PREFIX + b"bad"))
        events, status, diagnostic = collect_events(raw, 90, 150)
        self.assertEqual(status, "PARTIAL")
        self.assertEqual(len(events), 1)
        self.assertEqual(diagnostic, b"")
        self.assertNotIn("PRIVATE", json.dumps(events))

    def test_truncation_and_timeout_are_not_complete(self):
        raw = row() + b"\n" + PREFIX + b'{"stage":"truncated"}'
        events, status, _ = collect_events(raw, 90, 150)
        self.assertEqual(len(events), 1)
        self.assertEqual(status, "PARTIAL")
        self.assertEqual(collect_events(row(), 90, 150, interrupted=True)[1], "PARTIAL")
        self.assertEqual(collect_events(b"", 90, 150)[1], "NOT_OBSERVED")
        self.assertEqual(collect_events(b"", 90, 150, interrupted=True)[1], "PARTIAL")
        self.assertEqual(collect_events(b"x" * 1_000_001, 90, 150)[1], "PARTIAL")

    def test_limits_observation_count(self):
        events, status, _ = collect_events(b"\n".join([row()] * 513), 90, 150)
        self.assertEqual(len(events), 512)
        self.assertEqual(status, "PARTIAL")

    def test_postgres_stage_events_are_allowed_and_bounded(self):
        names = ("postgres.resolve", "postgres.connect", "postgres.inventory",
                 "postgres.identity", "postgres.query")
        raw = b"\n".join(row(stage=name) for name in names)
        events, status, diagnostic = collect_events(raw, 90, 150)
        self.assertEqual(status, "OBSERVED")
        self.assertEqual(set(stage_summary(events)), set(names))
        self.assertEqual(diagnostic, b"")
