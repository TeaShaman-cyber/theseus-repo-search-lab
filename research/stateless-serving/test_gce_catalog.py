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
