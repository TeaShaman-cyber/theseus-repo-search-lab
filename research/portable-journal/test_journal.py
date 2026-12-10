"""Integration against a dedicated synthetic PostgreSQL fixture."""
import os
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import psycopg
from adapter import Gateway, Journal
from postgres_journal import PostgresJournal

DB = "repo_search_feedback_issue162"
ROLE = "repo_search_journal_writer"


class PortableJournalTests(unittest.TestCase):
    def setUp(self):
        self.connect = lambda: psycopg.connect(os.environ["RS_TEST_DSN"], connect_timeout=5)
        self.journal = PostgresJournal(self.connect)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.local = Journal(Path(self.tmp.name) / "events.sqlite")

    def request(self, status="UNKNOWN"):
        gateway = Gateway(self.journal, Path("/unused"), "a"*40)
        with patch.object(gateway, "_execute", return_value=(
            {"status": status, "hits": []}, "none", [], "NOT_OBSERVED")):
            reply = gateway.query("search", "SYNTHETIC_QUERY")
        self.assertEqual(reply["trace_status"], "RECORDED")
        ref = reply["request_ref"]
        row = self.journal.get("requests", ref)
        self.assertNotIn("SYNTHETIC_QUERY", str(row))
        self.local.put("requests", ref, row)
        return ref

    def test_exact_feedback_replay_and_new_connection(self):
        ref = self.request()
        feedback = self.journal.feedback(ref, None, "NO_HIT", "UNKNOWN", "SYNTHETIC_NOTE")
        expected = self.local.feedback(ref, None, "NO_HIT", "UNKNOWN", "SYNTHETIC_NOTE")
        self.assertEqual(feedback, expected)
        fresh = PostgresJournal(self.connect)
        stored = fresh.get("feedback", feedback["feedback_ref"])
        self.assertEqual(stored["notes"], "SYNTHETIC_NOTE")
        self.assertEqual(fresh.feedback(ref, None, "NO_HIT", "UNKNOWN", "SYNTHETIC_NOTE")["status"], "UNCHANGED")
        self.assertEqual(fresh.get("feedback", feedback["feedback_ref"]), stored)
        self.assertEqual({k:v for k,v in stored.items() if k!="received_at"},
                         {k:v for k,v in self.local.get("feedback", expected["feedback_ref"]).items() if k!="received_at"})
        self.assertNotIn("SYNTHETIC_NOTE", str(fresh.review(100)))

    def test_detailed_observations_are_exact_ref_only(self):
        template = self.journal.get("requests", self.request())
        ref = uuid.uuid4().hex
        row = {**template, "request_ref": ref,
               "lexical_observations": {"schema": "theseus.lexical-observations.v1",
                                        "status": "COMPLETE", "started": 1,
                                        "attempts": [{"source_id": "fixture", "outcome": "ERROR"}]}}
        self.assertEqual(self.journal.put("requests", ref, row), "RECORDED")
        self.assertEqual(self.journal.get("requests", ref), row)
        self.local.put("requests", ref, row)
        for journal in (self.journal, self.local):
            record = next(r for r in journal.review(100)["problem_requests"] if r["request_ref"] == ref)
            self.assertNotIn("lexical_observations", record)

    def test_recovered_retry_is_visible_to_both_review_backends(self):
        template = self.journal.get("requests", self.request("FOUND"))
        ref = uuid.uuid4().hex
        retry = {"source_id": "poincare-proof-endpoints", "failure_stage": "FTS_MATCH_RANK",
                 "first_transport_class": "TIMEOUT", "first_elapsed_ms": 5000,
                 "second_elapsed_ms": 42, "outcome": "RECOVERED"}
        row = {**template, "request_ref": ref, "lexical_retry": retry}
        for journal in (self.journal, self.local):
            self.assertEqual(journal.put("requests", ref, row), "RECORDED")
            observed = next(r for r in journal.review(100)["problem_requests"] if r["request_ref"] == ref)
            self.assertEqual(observed["status"], "FOUND")
            self.assertEqual(observed["lexical_retry"], retry)

    def test_postgres_recovered_retry_is_visible_without_bulky_attempt_rows(self):
        template = self.journal.get("requests", self.request("FOUND"))
        ref = uuid.uuid4().hex
        row = {**template, "request_ref": ref, "postgres_retry_count": 1,
               "postgres_observations": {"status": "COMPLETE", "attempts": [{"outcome": "ERROR"}]}}
        for journal in (self.journal, self.local):
            self.assertEqual(journal.put("requests", ref, row), "RECORDED")
            self.assertEqual(journal.get("requests", ref), row)
            observed = next(r for r in journal.review(100)["problem_requests"] if r["request_ref"] == ref)
            self.assertEqual(observed["status"], "FOUND")
            self.assertEqual(observed["postgres_retry_count"], 1)
            self.assertNotIn("postgres_observations", observed)

    def test_conflicting_record_cannot_overwrite(self):
        ref = self.request()
        row = self.journal.get("requests", ref)
        with self.assertRaisesRegex(ValueError, "JOURNAL_READBACK_MISMATCH"):
            self.journal.put("requests", ref, {**row, "status": "FOUND"})
        self.assertEqual(self.journal.get("requests", ref), row)

    def test_concurrent_replay_is_idempotent(self):
        ref = self.request()
        def write(_):
            return self.journal.feedback(ref, None, "PARTIAL", "MIXED", None)
        with ThreadPoolExecutor(max_workers=4) as pool:
            rows = list(pool.map(write, range(4)))
        self.assertEqual(sorted(r["status"] for r in rows), ["RECORDED", "UNCHANGED", "UNCHANGED", "UNCHANGED"])
        self.assertEqual(len({r["feedback_ref"] for r in rows}), 1)

    def test_unknown_reference_and_invalid_bounds(self):
        with self.assertRaisesRegex(ValueError, "UNKNOWN_BASELINE_REQUEST"):
            self.journal.feedback("f"*32, None, "NO_HIT", "UNKNOWN", None)
        for limit in (0, 101, True):
            with self.assertRaises(ValueError):
                self.journal.review(limit)
        with self.assertRaises(ValueError):
            self.journal.get("other", "f"*32)

    def test_role_cannot_mutate_existing_records_or_create_tables(self):
        ref = self.request()
        statements = [
            ("UPDATE repo_search_journal.requests SET record=record WHERE ref=%s", (ref,)),
            ("DELETE FROM repo_search_journal.requests WHERE ref=%s", (ref,)),
            ("TRUNCATE repo_search_journal.feedback", ()),
            ("CREATE TABLE repo_search_journal.forbidden (id int)", ()),
        ]
        for sql, args in statements:
            with (
                self.subTest(sql=sql),
                self.assertRaises(psycopg.errors.InsufficientPrivilege),
                self.connect() as conn,
            ):
                conn.execute(sql, args)
        self.assertIsNotNone(self.journal.get("requests", ref))

    def test_storage_errors_are_sanitized_and_search_still_returns_result(self):
        def fail():
            raise psycopg.OperationalError("SYNTHETIC_SECRET_MARKER")
        broken = PostgresJournal(fail)
        with self.assertRaisesRegex(ValueError, "^JOURNAL_STORAGE_UNAVAILABLE$"):
            broken.get("requests", "f"*32)
        gateway = Gateway(broken, Path("/unused"), "a"*40)
        with patch.object(gateway, "_execute", return_value=(
            {"status":"FOUND"}, "none", [], "NOT_OBSERVED")):
            response = gateway.query("search", "x")
        self.assertEqual(response["result"], {"status":"FOUND"})
        self.assertEqual(response["trace_status"], "UNAVAILABLE")

    def test_scoped_login_can_assume_writer_but_not_mutate(self):
        def connect():
            conn = psycopg.connect(os.environ["RS_TEST_DSN"]+" user=repo_search_journal_runtime")
            conn.execute("SET ROLE repo_search_journal_writer")
            return conn
        journal = PostgresJournal(connect)
        ref = self.request()
        row = journal.get("requests",ref)
        self.assertEqual(row["request_ref"],ref)
        self.assertEqual(journal.feedback(ref,None,"OTHER","UNKNOWN",None)["status"],"RECORDED")
        with (
            self.assertRaises(psycopg.errors.InsufficientPrivilege),
            connect() as conn,
        ):
            conn.execute("UPDATE repo_search_journal.requests SET record=record WHERE ref=%s",(ref,))

    def test_wrong_database_or_owner_role_rejected(self):
        for dsn in ("dbname=postgres", "user=postgres"):
            def connect(dsn=dsn):
                return psycopg.connect(os.environ["RS_TEST_DSN"]+" "+dsn, connect_timeout=5)
            with self.assertRaisesRegex(ValueError, "^JOURNAL_DATABASE_MISMATCH$"):
                PostgresJournal(connect).get("requests", "f"*32)

class RuntimeConfigurationTests(unittest.TestCase):
    def test_absent_configuration_does_not_connect(self):
        from runtime_journal import configured_journal
        with patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(configured_journal())

    def test_fixed_target_and_verified_tls(self):
        from runtime_journal import configured_journal
        with patch.dict(os.environ, {"REPO_SEARCH_JOURNAL_PASSWORD":"synthetic"},clear=True), \
             patch("runtime_journal.psycopg.connect") as connect:
            journal = configured_journal()
            journal._connect()
            kwargs = connect.call_args.kwargs
            self.assertEqual(kwargs["host"], "ep-red-mountain-bg4gbfcy.c-9.eu-central-1.aws.neon.tech")
            self.assertEqual(kwargs["dbname"], DB)
            self.assertEqual(kwargs["user"], "repo_search_journal_runtime")
            connect.return_value.execute.assert_called_once_with("SET ROLE repo_search_journal_writer")
            self.assertEqual(kwargs["sslmode"], "verify-full")
            import certifi
            self.assertEqual(kwargs["sslrootcert"],certifi.where())
            self.assertTrue(Path(certifi.where()).is_file())
            self.assertEqual(kwargs["channel_binding"], "require")

class DiagnosticTests(unittest.TestCase):
    def test_only_fixed_error_class_without_secret_material(self):
        from postgres_journal import storage_error_class
        for message, expected in [
            ("could not read root certificate file PRIVATE_MARKER", "TLS_CERTIFICATE"),
            ("password authentication failed PRIVATE_MARKER", "AUTHENTICATION"),
            ("unsupported startup parameter: options PRIVATE_MARKER", "STARTUP_PARAMETER"),
            ("channel binding required PRIVATE_MARKER", "CHANNEL_BINDING"),
            ("could not translate host name PRIVATE_MARKER", "DNS"),
            ("connection timed out PRIVATE_MARKER", "TIMEOUT"),
            ("PRIVATE_MARKER", "OTHER"),
        ]:
            with self.subTest(expected=expected):
                self.assertEqual(storage_error_class(psycopg.OperationalError(message)),expected)


if __name__ == "__main__":
    unittest.main()
