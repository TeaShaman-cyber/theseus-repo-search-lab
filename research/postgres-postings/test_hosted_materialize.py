"""Deterministic orchestration controls; no real cloud credentials."""
import unittest
from unittest.mock import Mock, call

import psycopg
from hosted_materialize import HOST, loader_options, reconcile

RESULT = {"status": "VERIFIED", "created": False}


class ReconcileTests(unittest.TestCase):
    def test_existing_generation_is_read_only(self):
        verify = Mock(return_value=RESULT)
        apply = Mock()
        self.assertEqual(reconcile("materialize", verify, apply, Mock()), RESULT)
        apply.assert_not_called()

    def test_verify_missing_never_writes(self):
        apply = Mock()
        with self.assertRaisesRegex(ValueError, "generation missing"):
            reconcile("verify", Mock(return_value=None), apply, Mock())
        apply.assert_not_called()

    def test_transient_rollback_reconciles_then_retries(self):
        verify = Mock(side_effect=[None, None, RESULT])
        apply = Mock(side_effect=[psycopg.errors.SerializationFailure(), {**RESULT, "created": True}])
        pause = Mock()
        self.assertEqual(reconcile("materialize", verify, apply, pause)["created"], True)
        self.assertEqual(apply.call_count, 2)
        self.assertEqual(pause.call_args_list, [call(1)])

    def test_commit_reply_lost_recovers_without_second_write(self):
        verify = Mock(side_effect=[None, RESULT])
        apply = Mock(side_effect=psycopg.errors.ConnectionFailure())
        self.assertEqual(reconcile("materialize", verify, apply, Mock()), RESULT)
        self.assertEqual(apply.call_count, 1)

    def test_permission_denied_not_retried(self):
        apply = Mock(side_effect=psycopg.errors.InsufficientPrivilege())
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            reconcile("materialize", Mock(return_value=None), apply, Mock())
        self.assertEqual(apply.call_count, 1)

    def test_unknown_postcondition_stops_retry(self):
        apply = Mock(side_effect=psycopg.errors.ConnectionFailure())
        verify = Mock(side_effect=[None, psycopg.errors.ConnectionFailure()])
        with self.assertRaises(psycopg.errors.ConnectionFailure):
            reconcile("materialize", verify, apply, Mock())
        self.assertEqual(apply.call_count, 1)

    def test_retry_budget_is_finite(self):
        apply = Mock(side_effect=psycopg.errors.SerializationFailure())
        pause = Mock()
        with self.assertRaises(psycopg.errors.SerializationFailure):
            reconcile("materialize", Mock(return_value=None), apply, pause)
        self.assertEqual(apply.call_count, 3)
        self.assertEqual(pause.call_args_list, [call(1), call(2)])


class LoaderOptionsTests(unittest.TestCase):
    def test_scoped_direct_connection_requires_verified_tls(self):
        opts = loader_options(f"postgresql://repo_search_loader:fixture@{HOST}/repo_search?sslmode=require")
        self.assertEqual(opts["sslmode"], "verify-full")
        self.assertEqual(opts["user"], "repo_search_loader")

    def test_owner_or_other_endpoint_is_not_admitted(self):
        for uri in (
            f"postgresql://repo_search_owner:fixture@{HOST}/repo_search",
            "postgresql://repo_search_loader:fixture@ep-other.neon.tech/repo_search",
        ):
            with self.subTest(uri=uri), self.assertRaisesRegex(ValueError, "unexpected loader"):
                loader_options(uri)




class MultiShardLoaderTests(unittest.TestCase):
    def test_loader_options_are_bound_to_selected_shard(self):
        from shard_plan import shard_config

        for shard in ("01", "02"):
            cfg = shard_config(shard)
            uri = f"postgresql://repo_search_loader:fixture@{cfg['host']}/repo_search?sslmode=require"
            self.assertEqual(loader_options(uri, shard)["host"], cfg["host"])
        cfg = shard_config("02")
        uri = f"postgresql://repo_search_loader:fixture@{cfg['host']}/repo_search?sslmode=require"
        with self.assertRaisesRegex(ValueError, "unexpected loader"):
            loader_options(uri, "01")

class LoaderFileTests(unittest.TestCase):
    def test_loader_uri_file_requires_private_regular_file(self):
        import os
        import tempfile
        from pathlib import Path

        from hosted_materialize import read_loader_uri

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dsn"
            path.write_text("postgresql://fixture", encoding="utf-8")
            path.chmod(0o600)
            self.assertEqual(read_loader_uri(str(path)), "postgresql://fixture")
            path.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "unsafe loader"):
                read_loader_uri(str(path))
            target = Path(directory) / "target"
            target.write_text("postgresql://fixture", encoding="utf-8")
            target.chmod(0o600)
            link = Path(directory) / "link"
            os.symlink(target, link)
            with self.assertRaisesRegex(ValueError, "loader connection file"):
                read_loader_uri(str(link))


class VerificationMismatchTests(unittest.TestCase):
    def test_postcommit_missing_is_not_replayed(self):
        apply = Mock(return_value={**RESULT, "created": True})
        with self.assertRaisesRegex(ValueError, "post-commit verification mismatch"):
            reconcile("materialize", Mock(return_value=None), apply, Mock())
        apply.assert_called_once()


class DiagnosticTests(unittest.TestCase):
    def test_bad_loader_fields_are_distinguished_without_echoing_values(self):
        from hosted_materialize import failure_receipt

        cases = (
            ("postgresql://repo_search_loader:fixture@ep-other.neon.tech/repo_search", "LOADER_HOST_MISMATCH"),
            (f"postgresql://repo_search_owner:fixture@{HOST}/repo_search", "LOADER_ROLE_MISMATCH"),
            (f"postgresql://repo_search_loader:fixture@{HOST}/other", "LOADER_DATABASE_MISMATCH"),
            ("not-a-uri-fixture", "LOADER_DSN_INVALID"),
        )
        for uri, code in cases:
            with self.subTest(code=code):
                with self.assertRaises(ValueError) as caught:
                    loader_options(uri)
                report = failure_receipt(caught.exception, {"phase": "CONFIGURATION"})
                self.assertEqual(report["error_code"], code)
                self.assertNotIn("fixture", str(report))
                self.assertNotIn(uri, str(report))

    def test_missing_generation_is_explicit(self):
        from hosted_materialize import failure_receipt

        with self.assertRaises(ValueError) as caught:
            reconcile("verify", Mock(return_value=None), Mock(), Mock())
        report = failure_receipt(caught.exception, {"phase": "VERIFY_GENERATION"})
        self.assertEqual(report["error_code"], "GENERATION_MISSING")

    def test_unclassified_exception_does_not_publish_message(self):
        from hosted_materialize import failure_receipt

        report = failure_receipt(ValueError("secret-fixture"), {"phase": "CONNECT"})
        self.assertEqual(report["error_code"], "UNCLASSIFIED")
        self.assertEqual(report["phase"], "CONNECT")
        self.assertNotIn("secret-fixture", str(report))


class FailureLocationTests(unittest.TestCase):
    def test_receipt_has_location_but_no_exception_text_or_locals(self):
        from hosted_materialize import failure_receipt

        def failing_operation():
            private_fixture = "secret-canary"
            raise ValueError(private_fixture)

        try:
            failing_operation()
        except ValueError as exc:
            receipt = failure_receipt(exc, {"phase": "VERIFY_GENERATION"})
        else:
            self.fail("fixture must fail")
        self.assertEqual(receipt["frames"][-1]["function"], "failing_operation")
        self.assertGreater(receipt["frames"][-1]["line"], 0)
        self.assertNotIn("secret-canary", str(receipt))
        self.assertNotIn("private_fixture", str(receipt))


class SharedParityDiagnosticsTests(unittest.TestCase):
    def test_compact_readback_is_default_and_never_falls_back_to_csv(self):
        from unittest.mock import patch

        from materialize import GenerationValidationError, verify_data
        with (patch("materialize.verify_blocks", return_value={"rows": {"sources": 1}}) as blocks,
              patch("materialize._readback") as csv_oracle,
              patch("materialize._search_controls", return_value={"controls": 1}) as scorer):
            conn, stage = Mock(), Mock()
            self.assertEqual(verify_data(conn, stage, "fixture", {}, compact=True),
                             ({"sources": 1}, {"controls": 1}))
            blocks.assert_called_once_with(conn, stage, "fixture", compact=True)
            blocks.side_effect = ValueError("bad digest")
            with self.assertRaisesRegex(GenerationValidationError, "generation readback mismatch"):
                verify_data(conn, stage, "fixture", {})
            csv_oracle.assert_not_called()
            scorer.assert_called_once()

    def test_shared_validation_distinguishes_rows_and_scorer(self):
        from unittest.mock import patch

        from hosted_materialize import failure_receipt
        from materialize import verify_data

        for target, code in (("verify_blocks", "ROWS_MISMATCH"),
                             ("_search_controls", "SCORER_MISMATCH")):
            with self.subTest(target=target), \
                    patch("materialize.verify_blocks", return_value={"rows": {"sources": 1}}) as rows, \
                    patch("materialize._search_controls", return_value={"controls": 1}) as scorer:
                (rows if target == "verify_blocks" else scorer).side_effect = ValueError("fixture-private-value")
                with self.assertRaises(ValueError) as caught:
                    verify_data(Mock(), Mock(), "fixture", {})
                receipt = failure_receipt(caught.exception, {"phase": "MATERIALIZE"})
                self.assertEqual(receipt["error_code"], code)
                self.assertNotIn("fixture-private-value", str(receipt))


class ShardPlanTests(unittest.TestCase):
    def test_wave_is_unique_and_admits_science_corpora(self):
        from pathlib import Path

        from shard_plan import planned_sources

        root = Path(__file__).resolve().parents[2]
        sources = planned_sources(root, "shard-01")
        self.assertEqual(len(sources), 34)
        self.assertEqual(len(set(sources)), len(sources))
        self.assertIn("mathlib-analysis", sources)
        self.assertIn("theseus-digamma", sources)
        self.assertEqual(planned_sources(root, "zeta23"), ["zeta23"])

    def test_unassigned_source_fails_before_load(self):
        from pathlib import Path

        from shard_plan import planned_sources

        with self.assertRaises(ValueError):
            planned_sources(Path(__file__).resolve().parents[2], "not-an-accepted-source")

    def test_capacity_admission_is_bounded(self):
        from shard_plan import CAPACITY_BYTES, reserve_bytes

        self.assertEqual(reserve_bytes(10), 50)
        self.assertEqual(reserve_bytes(0), 0)
        from hosted_materialize import ensure_capacity

        conn = Mock()
        conn.execute.return_value.fetchone.return_value = (CAPACITY_BYTES - 49,)
        with self.assertRaisesRegex(ValueError, "capacity"):
            ensure_capacity(conn, 10)
        conn.execute.return_value.fetchone.return_value = (CAPACITY_BYTES - 50,)
        self.assertEqual(ensure_capacity(conn, 10), CAPACITY_BYTES - 50)


class ReaderGrantTests(unittest.TestCase):
    def test_grants_are_fixed_to_the_verified_generation_and_read_only_role(self):
        from materialize import grant_verified_reader

        conn = Mock()
        grant_verified_reader(conn, "rs_pg_fixture")
        statements = [entry.args[0].as_string() for entry in conn.execute.call_args_list]
        self.assertEqual(statements[0], 'GRANT USAGE ON SCHEMA "rs_pg_fixture" TO "repo_search_reader"')
        self.assertEqual(len(statements), 7)
        self.assertEqual(set(statements[1:]), {
            f'GRANT SELECT ON TABLE "rs_pg_fixture"."{table}" TO "repo_search_reader"'
            for table in ("meta", "nodes", "sources", "lengths", "postings", "generation_receipt")
        })


class MultiShardFailureTests(unittest.TestCase):
    def test_failed_inventory_never_routes_to_other_shard(self):
        from contextlib import contextmanager
        from unittest.mock import patch

        from runtime_postgres import discovered_shard_reader

        from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
        from theseus_repo_search.errors import RepoSearchError
        item = AcceptedCorpus('sample', 'tag', 'asset', 'receipt', 'descriptor',
                              'a'*64, 'b'*64, split_projection_sha256='c'*64)
        catalog = AcceptedCatalog('theseus.repo-search.accepted-catalog.v1', 'owner/repo', (item,))

        @contextmanager
        def unavailable(_):
            raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "fixture unavailable")
            yield

        @contextmanager
        def first(_):
            yield Mock()

        reader = discovered_shard_reader(catalog, (first, unavailable))
        with patch("runtime_postgres.discover_generation_pins",
                   return_value=({"sample": "a"*64}, frozenset())):
            for _ in range(2):
                with self.assertRaisesRegex(RepoSearchError, "inventory"):
                    reader._pin(item)


class PublishedRoutingReadTests(unittest.TestCase):
    def test_selected_shard_failure_preserves_healthy_source(self):
        from contextlib import contextmanager
        from dataclasses import replace
        from unittest.mock import patch

        from runtime_postgres import published_reader

        from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
        from theseus_repo_search.errors import RepoSearchError

        item = AcceptedCorpus("sample", "tag", "asset", "receipt", "descriptor",
                              "a"*64, "b"*64, split_projection_sha256="c"*64)
        second = replace(item, source_id="second", artifact_identity="d"*64)
        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1",
                                  "owner/repo", (item, second))
        records = {"schema": "theseus.repo-search.published-routes.v1", "routes": [
            {"source_id": i.source_id, "artifact_identity": i.artifact_identity,
             "split_pin": i.split_projection_sha256, "generation_id": g*64,
             "shard_id": s}
            for i, g, s in ((item, "e", "shard-01"), (second, "f", "shard-02"))
        ]}
        selected = []

        @contextmanager
        def connect(route):
            selected.append(route.shard_id)
            if route.shard_id == "shard-02":
                raise psycopg.errors.ConnectionFailure()
            yield Mock()

        reader = published_reader(catalog, records, connect)
        from theseus_repo_search.model import EvidenceGrade
        from theseus_repo_search.retrieval import SearchHit

        witness = SearchHit(
            None, None, "git", "a"*40, None, "fixture.py", 1, 2,
            EvidenceGrade.LEXICAL_HIT, 0.1, "verified fixture hit", True,
            match_mode="single_term", source_row_id="row-1",
        )
        with patch("pg_reader.federated_reader.search_generation", return_value=[witness]):
            result = reader.search_catalog(catalog, query="fixture", mode="evidence", limit=2)
            self.assertEqual(result.searched_corpora, 1)
            self.assertEqual([x.source_id for x in result.unavailable_corpora], ["second"])
            self.assertEqual(result.unavailable_corpora[0].code, "UNAVAILABLE_POSTGRES_CORPUS")
            self.assertEqual([x.source_id for x in result.hits], ["sample"])
            self.assertEqual(result.hits[0].hit.text, "verified fixture hit")
            selected.clear()
            result = reader.search_catalog(catalog, query="fixture", source_id="sample",
                                           mode="evidence", limit=2)
            self.assertEqual(result.searched_corpora, 1)
            self.assertEqual(selected, ["shard-01"])
            with self.assertRaises(RepoSearchError), reader.open(second):
                self.fail("unavailable shard opened")

    def test_invalid_publication_is_integrity_failure(self):
        from runtime_postgres import published_reader

        from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
        from theseus_repo_search.errors import RepoSearchError

        item = AcceptedCorpus("sample", "tag", "asset", "receipt", "descriptor",
                              "a"*64, "b"*64, split_projection_sha256="c"*64)
        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1",
                                  "owner/repo", (item,))
        for document in ({"schema": "wrong", "routes": []},
                         {"schema": "theseus.repo-search.published-routes.v1", "routes": {}}):
            with self.subTest(document=document), self.assertRaises(RepoSearchError) as caught:
                published_reader(catalog, document, Mock())
            self.assertEqual(caught.exception.code, "BLOCKED_PROJECTION_INTEGRITY")

    def test_missing_publication_is_unavailable_not_a_key_error(self):
        from contextlib import contextmanager
        from dataclasses import replace
        from unittest.mock import patch

        from runtime_postgres import published_reader

        from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus

        item = AcceptedCorpus("sample", "tag", "asset", "receipt", "descriptor",
                              "a"*64, "b"*64, split_projection_sha256="c"*64)
        second = replace(item, source_id="second", artifact_identity="d"*64)
        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1",
                                  "owner/repo", (item, second))
        records = {"schema": "theseus.repo-search.published-routes.v1", "routes": [
            {"source_id": item.source_id, "artifact_identity": item.artifact_identity,
             "split_pin": item.split_projection_sha256, "generation_id": "e"*64,
             "shard_id": "shard-01"},
        ]}
        @contextmanager
        def connect(_route):
            yield Mock()

        reader = published_reader(catalog, records, connect)
        with patch("pg_reader.federated_reader.search_generation", return_value=[]):
            result = reader.search_catalog(catalog, query="fixture", mode="evidence", limit=2)
        self.assertEqual(result.searched_corpora, 1)
        self.assertEqual([x.source_id for x in result.unavailable_corpora], ["second"])
        self.assertEqual(result.unavailable_corpora[0].code, "UNAVAILABLE_POSTGRES_CORPUS")
