"""Contract tests for the shared authenticated GCE catalog reader."""
import hashlib
import json
import unittest
from dataclasses import asdict, replace
from unittest.mock import Mock, patch

from gce_catalog import (
    CatalogReader,
    decode_result,
    encode_result,
    request_options,
    routes_for,
)

from theseus_repo_search.accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
    accepted_catalog_sha256,
)
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.model import EvidenceGrade
from theseus_repo_search.multicorpus import (
    MultiCorpusHit,
    MultiCorpusResult,
    UnavailableCorpus,
)
from theseus_repo_search.retrieval import SearchHit

GIT = AcceptedCorpus("git-a", "tag", "pkg", "receipt", "descriptor", "a"*64, "b"*64,
                     split_projection_sha256="c"*64)
ARCHIVE = replace(GIT, source_id="archive-b", artifact_identity="d"*64)
CATALOG = AcceptedCatalog("fixture", "owner/repo", (GIT, ARCHIVE))
AUTHORITY = {"kind": "archive", "url": "https://example.invalid/a.zip", "sha256": "e"*64,
             "format": "zip", "subdir": ""}
GIT_AUTH = {"kind": "git", "repo": "owner/repo", "commit": "f"*40, "subdir": ""}
ROUTES = {"schema": "theseus.repo-search.gce-catalog-routes.v1", "routes": [
    {"source_id": i.source_id, "artifact_identity": i.artifact_identity,
     "split_pin": i.split_projection_sha256, "generation_id": pin, "shard_id": "shard-01",
     "authority": auth}
    for i, pin, auth in ((GIT, "1"*64, GIT_AUTH), (ARCHIVE, "2"*64, AUTHORITY))]}
OPTS = {"source_id": None, "query": "example", "limit": 2, "mode": "discovery",
        "grouped": False, "prefer_graph": False, "ranking": "local-rank", "snapshot_budget": None}
HIT = SearchHit("lean:A", "A", "archive", "e"*64, AUTHORITY, None, None, None,
                EvidenceGrade.LEXICAL_HIT, 0.0, None, True, "discovery", "exact")
RESULT = MultiCorpusResult(accepted_catalog_sha256(CATALOG), 2, (),
                           (MultiCorpusHit("archive-b::lean:A", ARCHIVE.source_id, 1, HIT),))
PAYLOAD = {"options": OPTS, "generations": {"git-a": "1"*64, "archive-b": "2"*64},
           "result": asdict(RESULT)}


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.routes = routes_for(CATALOG, ROUTES)

    def test_broad_result_preserves_archive_provenance(self):
        self.assertEqual(decode_result(CATALOG, self.routes, OPTS, PAYLOAD), RESULT)

    def test_generation_and_coverage_must_match(self):
        for changed in ({"generations": {"git-a": "0"*64, "archive-b": "2"*64}},
                        {"generations": {"archive-b": "2"*64}},
                        {"result": {**PAYLOAD["result"], "searched_corpora": 1}},
                        {"options": {**OPTS, "query": "different"}}):
            with self.subTest(changed=changed), self.assertRaises(RepoSearchError):
                decode_result(CATALOG, self.routes, OPTS, {**PAYLOAD, **changed})

    def test_reject_wrong_authority_or_candidate(self):
        for hit in (replace(HIT, source_revision="0"*64),
                    replace(HIT, evidence_grade=EvidenceGrade.STATIC_REFERENCE)):
            r = replace(RESULT, hits=(replace(RESULT.hits[0], hit=hit),))
            with self.assertRaises(RepoSearchError):
                decode_result(CATALOG, self.routes, OPTS, {**PAYLOAD, "result": asdict(r)})

    def test_partial_coverage_is_not_search_miss(self):
        r = replace(RESULT, searched_corpora=1,
                    unavailable_corpora=(UnavailableCorpus("git-a", "UNAVAILABLE_POSTGRES_CORPUS", "unavailable"),))
        self.assertEqual(decode_result(CATALOG, self.routes, OPTS,
                         {**PAYLOAD, "result": asdict(r), "generations": {"archive-b": "2"*64}}), r)

    def test_reject_unknown_and_invalid_bounds_before_network(self):
        request = Mock()
        reader = CatalogReader(CATALOG, self.routes, "a"*43, read=request)
        for kwargs in ({"source_id": "unknown"}, {"limit": True}, {"mode": "bad"}, {"query": "x"*513}):
            with self.subTest(kwargs=kwargs), self.assertRaises(RepoSearchError):
                reader.search_catalog(CATALOG, **{**OPTS, **kwargs})
        request.assert_not_called()

    def test_one_transport_call_for_entire_catalog(self):
        request = Mock(return_value=PAYLOAD)
        reader = CatalogReader(CATALOG, self.routes, "a"*43, read=request)
        self.assertEqual(reader.search_catalog(CATALOG, **OPTS), RESULT)
        request.assert_called_once()
        self.assertTrue(request.call_args.args[0].full_url.endswith("/v2/search"))

    def test_client_selects_exact_catalog_digest(self):
        reader = CatalogReader(CATALOG, self.routes, "a"*43, read=Mock(return_value=PAYLOAD))
        reader.search_catalog(CATALOG, **OPTS)
        self.assertEqual(reader.read.call_args.args[0].get_header("X-repo-search-catalog"),
                         accepted_catalog_sha256(CATALOG))

    def test_transition_selects_both_snapshots_and_rejects_unknown(self):
        from gce_lookup import operation_for
        from reserve_api import CatalogView, make_app
        from starlette.testclient import TestClient

        newer = replace(CATALOG, corpora=(replace(GIT, artifact_identity="3"*64), ARCHIVE))
        current_routes = {**ROUTES, "routes": [
            {**ROUTES["routes"][0], "artifact_identity": "3"*64, "generation_id": "4"*64}, ROUTES["routes"][1]]}
        routes = routes_for(newer, current_routes)
        old_search, new_search = Mock(return_value={"snapshot": "old"}), Mock(return_value={"snapshot": "new"})
        old_lookup, new_lookup = Mock(return_value={"snapshot": "old"}), Mock(return_value={"snapshot": "new"})
        token = "x"*43
        app = make_app(hashlib.sha256(token.encode()).hexdigest(), frozenset({"git-a"}), Mock(),
                       catalog=newer, catalog_search=new_search, catalog_routes=routes, catalog_lookup=new_lookup,
                       previous=CatalogView(CATALOG, old_search, self.routes, old_lookup))
        client = TestClient(app)
        auth = {"Authorization": "Bearer " + token}
        old, new = accepted_catalog_sha256(CATALOG), accepted_catalog_sha256(newer)
        self.assertEqual(client.post("/v2/search", json=OPTS).status_code, 401)
        self.assertEqual(client.post("/v2/search", json=OPTS, headers=auth).json(), {"snapshot": "old"})
        for digest, expected, generation in ((old, "old", "1"*64), (new, "new", "4"*64)):
            self.assertEqual(client.post("/v2/search", json=OPTS,
                headers={**auth, "X-Repo-Search-Catalog": digest}).json(), {"snapshot": expected})
            lookup = {"source_id": "git-a", "catalog_sha256": digest, "generation_id": generation,
                      "operation": operation_for("SELECT id FROM nodes WHERE id = ?"), "parameters": ["lean:A"]}
            self.assertEqual(client.post("/v2/lookup", json=lookup, headers=auth).json(), {"snapshot": expected})
            self.assertEqual(client.post("/v2/lookup", json={**lookup, "generation_id": "0"*64}, headers=auth).status_code, 400)
        for digest in ("0"*64, "", "invalid"):
            self.assertEqual(client.post("/v2/search", json=OPTS,
                headers={**auth, "X-Repo-Search-Catalog": digest}).status_code, 400)
        self.assertEqual(client.post("/v2/search", json=OPTS,
            headers=[*auth.items(), ("X-Repo-Search-Catalog", old), ("X-Repo-Search-Catalog", new)]).status_code, 400)
        self.assertEqual((old_search.call_count, new_search.call_count, old_lookup.call_count, new_lookup.call_count),
                         (2,1,1,1))

    def test_previous_view_is_bound_to_its_own_route_file(self):
        from pathlib import Path

        from reserve_api import local_previous_view

        from theseus_repo_search.accepted_catalog import load_accepted_catalog

        root = Path(__file__).resolve().parents[2]
        catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
        with patch("reserve_api.local_connection") as connect, patch(
                "reserve_api.local_catalog_search") as search, patch("gce_lookup.local_lookup") as lookup:
            view = local_previous_view(root)
        self.assertEqual(view.catalog, catalog)
        self.assertEqual(view.routes, routes_for(catalog))
        self.assertEqual(search.call_args.args[0], catalog)
        self.assertEqual(routes_for(catalog, search.call_args.args[1]), view.routes)
        lookup.assert_called_once_with(catalog, view.routes, connect.return_value)
        self.assertIs(view.lookup, lookup.return_value)
        self.assertIs(view.search, search.return_value)

    def test_reject_bad_routes(self):
        with self.assertRaises(RepoSearchError):
            routes_for(CATALOG, {**ROUTES, "routes": ROUTES["routes"][:1]})

    def test_request_has_closed_shape(self):
        self.assertEqual(request_options(CATALOG, OPTS), OPTS)
        with self.assertRaises(RepoSearchError):
            request_options(CATALOG, {**OPTS, "sql": "unexpected"})

    def test_observed_generation_receipt_required(self):
        rows = [{"source_id": source, "generation_id": pin, "outcome": "OK", "stage": "QUERY"}
                for source, pin in PAYLOAD["generations"].items()]
        self.assertEqual(encode_result(RESULT, OPTS, {"status": "COMPLETE", "attempts": rows}), PAYLOAD)
        for receipt in ({"status": "TRUNCATED", "attempts": rows},
                        {"status": "COMPLETE", "attempts": rows + rows[:1]}):
            with self.assertRaises(RepoSearchError):
                encode_result(RESULT, OPTS, receipt)

    def test_shared_http_boundary(self):
        from reserve_api import make_app
        from starlette.testclient import TestClient

        token = "x"*43
        reader, legacy = Mock(return_value=PAYLOAD), Mock(return_value={"status": "FOUND"})
        app = make_app(hashlib.sha256(token.encode()).hexdigest(), frozenset({"git-a"}), legacy,
                       catalog=CATALOG, catalog_search=reader)
        client = TestClient(app)
        self.assertEqual(client.post("/v2/search", json=OPTS).status_code, 401)
        auth = {"Authorization": "Bearer " + token}
        self.assertEqual(client.post("/v2/search", json={**OPTS, "source_id": "missing"}, headers=auth).status_code, 400)
        reader.assert_not_called()
        response = client.post("/v2/search", json=OPTS, headers=auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), json.loads(json.dumps(PAYLOAD)))
        reader.assert_called_once_with(OPTS)
        self.assertEqual(client.post("/v1/search", json={"source_id":"git-a","query":"x","limit":1}, headers=auth).status_code, 200)

    def test_shared_client_profiles_do_not_call_neon(self):
        from runtime_federation import _configured_reader
        from workbench_postgres import configured_workbench_postgres

        env = {"REPO_SEARCH_POSTGRES_PROFILE": "gce-https",
               "REPO_SEARCH_LEXICAL_BACKEND": "postgres", "VERCEL_ENV": "preview"}
        reader = CatalogReader(CATALOG, self.routes, "a"*43, read=Mock(return_value=PAYLOAD))
        with patch("runtime_federation.configured_catalog_reader", return_value=reader), patch(
                "runtime_federation.configured_postgres") as neon:
            federation = _configured_reader(CATALOG, None, env, "duckdb")
            self.assertEqual(federation.catalog_search(CATALOG, **OPTS), RESULT)
            neon.assert_not_called()
        with patch("gce_catalog.configured_catalog_reader", return_value=reader), patch(
                "workbench_postgres.reader_options") as neon:
            self.assertIs(configured_workbench_postgres(CATALOG, env), reader)
            neon.assert_not_called()

    def test_grouped_and_coverage_results(self):
        opts = {**OPTS, "grouped": True, "ranking": "coverage", "snapshot_budget": 3}
        result = replace(RESULT, groups=(RESULT.hits,), ranking="coverage",
                         candidate_limit_per_corpus=3, candidate_count=1, group_count=1)
        payload = {**PAYLOAD, "options": opts, "result": asdict(result)}
        self.assertEqual(decode_result(CATALOG, self.routes, opts, payload), result)
        for changes in ({"groups": ()}, {"groups": ((),)}, {"ranking": "local-rank"},
                        {"candidate_count": -1}, {"candidate_limit_per_corpus": 51}):
            with self.subTest(changes=changes), self.assertRaises(RepoSearchError):
                decode_result(CATALOG, self.routes, opts,
                              {**payload, "result": {**payload["result"], **changes}})

    def test_invalid_result_fields(self):
        for changes in ({"source_path": "../outside"}, {"source_start_line": 0},
                        {"declaration_id": 7}, {"source_path": "/absolute"}):
            result = replace(RESULT, hits=(replace(RESULT.hits[0], hit=replace(HIT, **changes)),))
            with self.subTest(changes=changes), self.assertRaises(RepoSearchError):
                decode_result(CATALOG, self.routes, OPTS, {**PAYLOAD, "result": asdict(result)})
        for changes in ({"local_rank": 0}, {"candidate_id": "wrong"}):
            result = replace(RESULT, hits=(replace(RESULT.hits[0], **changes),))
            with self.assertRaises(RepoSearchError):
                decode_result(CATALOG, self.routes, OPTS, {**PAYLOAD, "result": asdict(result)})

    def test_invalid_route_authority_and_placement(self):
        for changes in ({"shard_id": "shard-02"}, {"authority": None},
                        {"authority": {**GIT_AUTH, "unknown": 1}},
                        {"authority": {**GIT_AUTH, "commit": "invalid"}}):
            with self.subTest(changes=changes), self.assertRaises(RepoSearchError):
                routes_for(CATALOG, {**ROUTES, "routes": [
                    {**ROUTES["routes"][0], **changes}, ROUTES["routes"][1]]})

    def test_client_identity_and_context(self):
        from gce_catalog import configured_catalog_reader
        from gce_lookup import LookupReader

        with patch("gce_catalog.routes_for", return_value=self.routes):
            reader = configured_catalog_reader(CATALOG, {})
        with self.assertRaises(RepoSearchError):
            reader.search_catalog(CATALOG, **OPTS)
        with self.assertRaises(RepoSearchError):
            reader.search_catalog(replace(CATALOG, corpora=(GIT,)), **OPTS)
        with self.assertRaises(RepoSearchError), reader.open(replace(GIT, source_id="other")):
            self.fail("unexpected context")
        with reader.open(GIT) as context:
            self.assertIsInstance(context, LookupReader)
            self.assertEqual(context.source, GIT.source_id)

    def test_server_uses_published_reader_and_actual_receipts(self):
        import time

        from pg_reader.observations import active_postgres
        from reserve_api import local_catalog_search

        def search(catalog, **options):
            self.assertEqual(catalog, CATALOG)
            self.assertEqual(options, OPTS)
            capture = active_postgres()
            for item in catalog.corpora:
                capture.add("shard-01", item, self.routes[item.source_id][0].generation_id,
                            1, "QUERY", time.monotonic_ns())
            return RESULT

        with patch("gce_catalog.routes_for", return_value=self.routes), patch(
                "reserve_api.local_connection"), patch("runtime_postgres.published_reader") as factory:
            factory.return_value.search_catalog.side_effect = search
            self.assertEqual(local_catalog_search(CATALOG)(OPTS), PAYLOAD)
            self.assertEqual(factory.call_args.kwargs["workers"], 2)
            self.assertTrue(factory.call_args.kwargs["indexed_phrase"])
            self.assertFalse(factory.call_args.kwargs["native_fts"])
            self.assertEqual(local_catalog_search(CATALOG,native_fts=True)(OPTS),PAYLOAD)
            self.assertTrue(factory.call_args.kwargs["native_fts"])

    def test_operator_configuration_is_strict(self):
        from reserve_api import selected_native_fts

        self.assertFalse(selected_native_fts({}))
        self.assertFalse(selected_native_fts({"REPO_SEARCH_GCE_LEXICAL_ENGINE":"postings"}))
        self.assertTrue(selected_native_fts({"REPO_SEARCH_GCE_LEXICAL_ENGINE":"pg_fts"}))
        with self.assertRaises(RepoSearchError):
            selected_native_fts({"REPO_SEARCH_GCE_LEXICAL_ENGINE":"unknown"})

    def test_real_route_file_matches_accepted_catalog(self):
        from pathlib import Path

        from theseus_repo_search.accepted_catalog import load_accepted_catalog

        catalog = load_accepted_catalog(Path(__file__).resolve().parents[2] / "producer/accepted-corpora.json")
        self.assertEqual(set(routes_for(catalog)), {item.source_id for item in catalog.corpora})

    def test_separate_cli_credential_does_not_change_legacy_auth(self):
        from reserve_api import make_app
        from starlette.testclient import TestClient

        primary, cli = "x"*43, "y"*43
        digest = hashlib.sha256(primary.encode()).hexdigest()
        cli_digest = hashlib.sha256(cli.encode()).hexdigest()
        reader = Mock(return_value=PAYLOAD)
        legacy = Mock(return_value={"status": "FOUND"})
        app = make_app(digest, frozenset({"git-a"}), legacy, catalog=CATALOG,
                       catalog_search=reader, cli_token_sha256=cli_digest)
        client = TestClient(app)
        cli_auth = {"Authorization": "Bearer " + cli}
        self.assertEqual(client.post("/v2/search", json=OPTS, headers=cli_auth).status_code, 200)
        self.assertEqual(client.post("/v2/search", json=OPTS, headers={"Authorization": "Bearer " + primary}).status_code, 200)
        self.assertEqual(client.post("/v1/search", json={"source_id":"git-a","query":"x","limit":1}, headers=cli_auth).status_code, 401)
        self.assertEqual(client.post("/v2/search", json=OPTS, headers={"Authorization":"Bearer wrong"}).status_code, 401)
        legacy.assert_not_called()
        for bad in ("invalid", digest, ""):
            with self.assertRaises(ValueError):
                make_app(digest, frozenset({"git-a"}), legacy, cli_token_sha256=bad)


class ContextSessionTests(unittest.TestCase):
    def test_one_transport_client_for_distinct_lookups_and_close(self):
        import httpx2 as httpx

        original = httpx.AsyncClient
        calls = []
        clients = []

        async def handler(request):
            options = json.loads(request.content)
            calls.append(options)
            return httpx.Response(200, json={"request": options, "rows": [options["parameters"]]})

        def factory(**kwargs):
            client = original(transport=httpx.MockTransport(handler), **kwargs)
            clients.append(client)
            return client

        reader = CatalogReader(CATALOG, routes_for(CATALOG, ROUTES), "x"*43)
        from runtime_reserve import capture_reserve

        with capture_reserve() as counts, patch("runtime_reserve.httpx.AsyncClient", side_effect=factory):
            with reader.open(GIT) as conn:
                for name in ("lean:A", "lean:B"):
                    self.assertEqual(conn.execute("SELECT id FROM nodes WHERE id = ?", (name,)).fetchone(), (name,))
            self.assertEqual(len(clients), 1)
            self.assertTrue(clients[0].is_closed)
        self.assertEqual(len(calls), 2)
        self.assertEqual(counts["gce_lookup_calls"], 2)
        self.assertEqual(counts["gce_lookup_errors"], 0)
        self.assertGreaterEqual(counts["gce_lookup_elapsed_ms"], 0)


    def test_session_closes_on_transport_error(self):
        import httpx2 as httpx

        original = httpx.AsyncClient
        clients = []

        async def handler(request):
            return httpx.Response(503, json={"error": "fixture"})

        def factory(**kwargs):
            client = original(transport=httpx.MockTransport(handler), **kwargs)
            clients.append(client)
            return client

        from runtime_reserve import capture_reserve

        reader = CatalogReader(CATALOG, routes_for(CATALOG, ROUTES), "x"*43)
        with (capture_reserve() as counts, patch("runtime_reserve.httpx.AsyncClient", side_effect=factory),
              self.assertRaises(RepoSearchError) as error, reader.open(GIT) as conn):
            conn.execute("SELECT id FROM nodes WHERE id = ?", ("lean:A",))
        self.assertEqual(error.exception.code, "UNAVAILABLE_RESERVE_TRANSPORT")
        self.assertEqual(len(clients), 1)
        self.assertTrue(clients[0].is_closed)
        self.assertEqual(counts["gce_lookup_errors"], 1)
