import asyncio
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from reserve_api import local_search, main, make_app
from starlette.testclient import TestClient

TOKEN = secrets.token_urlsafe(32)
AUTH = {"Authorization": "Bearer " + TOKEN}
BODY = {"source_id": "openai-euler", "query": "lean:Example.a", "limit": 1}


class ReserveAPITests(unittest.TestCase):
    def setUp(self):
        self.search = Mock(return_value={"status": "FOUND", "hits": [{"declaration_id": "lean:Example.a"}]})
        self.client = TestClient(make_app(hashlib.sha256(TOKEN.encode()).hexdigest(),
                                          frozenset({"openai-euler"}), self.search))

    def test_authentication_before_reader(self):
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            self.assertEqual(self.client.post("/v1/search", json=BODY, headers=headers).status_code, 401)
        self.search.assert_not_called()

    def test_scoped_search_keeps_payload(self):
        response = self.client.post("/v1/search", json=BODY, headers=AUTH)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), self.search.return_value)
        self.search.assert_called_once_with("openai-euler", "lean:Example.a", 1)
        self.assertEqual(response.headers["cache-control"], "no-store")

    def test_rejects_bad_requests_before_reader(self):
        for body in ({**BODY, "source_id": "unloaded"}, {**BODY, "limit": True},
                     {**BODY, "limit": 6}, {**BODY, "query": " "}, {**BODY, "query": "x"*513},
                     {**BODY, "sql": "unexpected"}, {"query": "x"}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post("/v1/search", json=body, headers=AUTH).status_code, 400)
        self.search.assert_not_called()

    def test_duplicate_json_and_oversize(self):
        headers = {**AUTH, "Content-Type": "application/json"}
        response = self.client.post("/v1/search", content='{"source_id":"openai-euler","query":"x","query":"y","limit":1}', headers=headers)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post("/v1/search", content=b"x"*8193, headers=headers).status_code, 413)
        self.search.assert_not_called()

    def test_body_deadline_and_query_bounds(self):
        actual_timeout = asyncio.timeout

        async def delayed(_):
            await asyncio.sleep(1)
            yield b"{}"

        with patch("reserve_api.Request.stream", delayed), patch(
                "reserve_api.asyncio.timeout", side_effect=lambda _: actual_timeout(0)) as deadline:
            response = self.client.post("/v1/search", json=BODY, headers=AUTH)
        deadline.assert_called_once_with(5)
        self.assertEqual((response.status_code, response.json()["code"]), (408, "BODY_TIMEOUT"))
        for query in ("😀"*513, "word "*17):
            response = self.client.post("/v1/search", json={**BODY, "query":query}, headers=AUTH)
            self.assertEqual((response.status_code, response.json()["code"]), (400, "REQUEST_BOUNDS"))
        self.search.assert_not_called()

    def test_internal_failure_is_not_exposed(self):
        self.search.side_effect = RuntimeError("internal detail")
        response = self.client.post("/v1/search", json=BODY, headers=AUTH)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("internal detail", response.text)

    def test_response_bound(self):
        self.search.return_value = {"status": "FOUND", "hits": ["x"*262145]}
        response = self.client.post("/v1/search", json=BODY, headers=AUTH)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "RESPONSE_LIMIT")

    def test_invalid_digest_rejected(self):
        with self.assertRaises(ValueError):
            make_app("invalid", frozenset({"openai-euler"}), self.search)

    def test_duplicate_authorization_and_wrong_content_type(self):
        duplicate = [("Authorization", "Bearer " + TOKEN), ("Authorization", "Bearer wrong")]
        self.assertEqual(self.client.post("/v1/search", json=BODY, headers=duplicate).status_code, 401)
        self.assertEqual(self.client.post("/v1/search", content=b"{}", headers=AUTH).status_code, 415)
        self.search.assert_not_called()

    def test_nested_json_is_rejected(self):
        response = self.client.post("/v1/search", content=b"["*2000+b"]"*2000,
                                    headers={**AUTH, "Content-Type":"application/json"})
        self.assertEqual(response.status_code, 400)
        self.search.assert_not_called()


class ReserveConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_search_in_flight(self):
        entered = threading.Event()
        release = threading.Event()

        def search(*args):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("fixture wait exceeded")
            return {"status": "FOUND"}

        app = make_app(hashlib.sha256(TOKEN.encode()).hexdigest(), frozenset({"openai-euler"}), search)
        async def post():
            messages = []
            received = False

            async def receive():
                nonlocal received
                if not received:
                    received = True
                    return {"type": "http.request", "body": json.dumps(BODY).encode(), "more_body": False}
                return {"type": "http.disconnect"}

            async def send(message):
                messages.append(message)

            await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                       "method": "POST", "scheme": "http", "path": "/v1/search", "root_path": "",
                       "query_string": b"", "headers": [(b"authorization", AUTH["Authorization"].encode()),
                                                          (b"content-type", b"application/json")]}, receive, send)
            return messages[0]["status"], json.loads(messages[1]["body"])

        task = asyncio.create_task(post())
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 2))
            self.assertEqual(await post(), (503, {"status": "UNAVAILABLE", "code": "BUSY"}))
        finally:
            release.set()
            first = await task
        self.assertEqual(first[0], 200)
        self.assertEqual((await post())[0], 200)

class ReserveWiringTests(unittest.TestCase):
    def setUp(self):
        # The hosted QA runner has its own PostgreSQL fixture environment.
        # These mocked wiring tests model the dedicated reserve process.
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_server_is_loopback_single_worker_and_no_proxy_headers(self):
        digest = hashlib.sha256(TOKEN.encode()).hexdigest()
        search = Mock(return_value={"status":"FOUND"})
        with patch.dict(os.environ, {"REPO_SEARCH_RESERVE_TOKEN_SHA256":digest}), \
                patch("reserve_api.local_search", return_value=search), patch("uvicorn.run") as run:
            main()
        app = run.call_args.args[0]
        self.assertEqual(run.call_args.kwargs["host"], "127.0.0.1")
        self.assertEqual(run.call_args.kwargs["workers"], 1)
        self.assertFalse(run.call_args.kwargs["proxy_headers"])
        self.assertFalse(run.call_args.kwargs["access_log"])
        self.assertEqual(TestClient(app).post("/v1/search",json=BODY).status_code,401)
        self.assertEqual(TestClient(app).post("/v1/search",json=BODY,headers=AUTH).status_code,200)
        search.assert_called_once_with("openai-euler","lean:Example.a",1)

    def test_catalog_startup_selects_operator_engine_for_both_snapshots(self):
        for engine, native in (("postings",False),("pg_fts",True)):
            with self.subTest(engine=engine), patch.dict(os.environ,{
                    "REPO_SEARCH_RESERVE_TOKEN_SHA256":hashlib.sha256(TOKEN.encode()).hexdigest(),
                    "REPO_SEARCH_GCE_CATALOG":"1",
                    "REPO_SEARCH_GCE_LEXICAL_ENGINE":engine,
                    "REPO_SEARCH_GCE_PREVIOUS_SNAPSHOT":"/fixture/previous",
                },clear=True), patch("reserve_api.local_search"), patch(
                    "reserve_api.local_catalog_search") as search, patch(
                    "reserve_api.local_previous_view") as previous, patch(
                    "reserve_api.local_connection"), patch("gce_lookup.local_lookup"), patch(
                    "reserve_api.make_app") as app, patch("uvicorn.run") as run:
                main()
                self.assertEqual(search.call_args.kwargs,{"native_fts":native})
                previous.assert_called_once_with(Path("/fixture/previous"),native_fts=native)
                self.assertIs(app.call_args.kwargs["previous"],previous.return_value)
                run.assert_called_once()

    def test_startup_rejects_missing_accepted_source(self):
        from theseus_repo_search.accepted_catalog import AcceptedCatalog
        with patch("theseus_repo_search.accepted_catalog.load_accepted_catalog",
                   return_value=AcceptedCatalog("fixture","owner/repo",())), patch("uvicorn.run") as run, self.assertRaises(ValueError):
            main()
        run.assert_not_called()

    def test_socket_connection_respects_remaining_read_budget(self):
        from contextlib import nullcontext

        from pg_reader.observations import read_deadline

        from theseus_repo_search.accepted_catalog import load_accepted_catalog
        from theseus_repo_search.errors import RepoSearchError

        catalog=load_accepted_catalog(Path(__file__).resolve().parents[2]/"producer/accepted-corpora.json")
        driver=Mock(return_value=nullcontext(Mock()))
        def discover(_, connect):
            with read_deadline(time.monotonic()+3.9), connect(None):
                pass
            self.assertEqual(driver.call_args.kwargs["connect_timeout"],3)
            driver.reset_mock()
            with read_deadline(time.monotonic()+1.5), self.assertRaises(RepoSearchError) as error, connect(None):
                self.fail("connection should not open")
            self.assertEqual(error.exception.transport_class,"DEADLINE")
            driver.assert_not_called()
            return SimpleNamespace(search_catalog=Mock(side_effect=RuntimeError("end fixture")))
        with patch.dict(sys.modules, {"psycopg":SimpleNamespace(connect=driver,Error=RuntimeError),
                                       "certifi":SimpleNamespace(where=lambda: "/fixture/ca.pem")}), \
                patch("runtime_postgres.discovered_reader",side_effect=discover), self.assertRaisesRegex(RuntimeError,"end fixture"):
            local_search(catalog)("openai-euler","lean:Example.a",1)

    def test_ambient_connection_override_rejected_before_driver(self):
        for key in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS"):
            with self.subTest(key=key), patch.dict(os.environ, {key:"fixture"}), patch(
                    "runtime_postgres.connection_factory") as factory:
                with self.assertRaisesRegex(ValueError, "ambient PostgreSQL"):
                    local_search(None)
                factory.assert_not_called()

    def test_adapter_pins_local_socket_and_keeps_scope(self):
        from theseus_repo_search.accepted_catalog import (
            accepted_catalog_sha256,
            load_accepted_catalog,
        )
        from theseus_repo_search.multicorpus import MultiCorpusResult

        catalog=load_accepted_catalog(Path(__file__).resolve().parents[2]/"producer/accepted-corpora.json")
        from unittest.mock import MagicMock
        connection=MagicMock()
        driver=Mock(return_value=connection)
        def discover(observed_catalog, connect):
            self.assertEqual(observed_catalog, catalog)
            with connect(None) as conn:
                self.assertIs(conn, connection)
            return SimpleNamespace(search_catalog=reader)
        from pg_reader.observations import active_postgres
        item = next(x for x in catalog.corpora if x.source_id == "openai-euler")

        def observed(*args, **kwargs):
            active_postgres().add("shard-01", item, "d"*64, 1, "QUERY", time.monotonic_ns())
            return MultiCorpusResult(accepted_catalog_sha256(catalog),1,(),())

        reader=Mock(side_effect=observed)
        with patch.dict(sys.modules, {"psycopg":SimpleNamespace(connect=driver,Error=RuntimeError),
                                       "certifi":SimpleNamespace(where=lambda: "/fixture/ca.pem")}), \
                patch("runtime_postgres.discovered_reader",side_effect=discover):
            result=local_search(catalog)("openai-euler","lean:Example.a",1)
        driver.assert_called_once_with(host="/var/run/postgresql",port=5432,dbname="repo_search",
                                       user="repo_search_reader",sslmode="disable",sslrootcert="/fixture/ca.pem",
                                       autocommit=True,prepare_threshold=None,connect_timeout=8)
        self.assertEqual(reader.call_args.kwargs["source_id"],"openai-euler")
        self.assertEqual(reader.call_args.kwargs["mode"],"evidence")
        self.assertEqual(result["catalog_sha256"],accepted_catalog_sha256(catalog))
        self.assertEqual(result["backend"],"postgres")
        self.assertEqual(result["searched_corpora"],1)
        self.assertEqual(result["hits"],[])
        self.assertEqual(result["generation_id"],"d"*64)


    def test_generation_observation_is_required_for_success(self):
        from pg_reader.observations import PostgresCapture

        from theseus_repo_search.errors import RepoSearchError

        def row(generation):
            return {"source_id":"openai-euler","outcome":"OK","stage":"QUERY","generation_id":generation}

        with patch("runtime_postgres.connection_factory"), patch("runtime_postgres.discovered_reader"), patch(
                "theseus_repo_search.cli.agent_search_payload",return_value={"status":"FOUND"}):
            for receipt in (
                    {"status":"TRUNCATED","attempts":[row("d"*64)]},
                    {"status":"COMPLETE","attempts":[]},
                    {"status":"COMPLETE","attempts":[row("d"*64),row("e"*64)]},
                    {"status":"COMPLETE","attempts":[row("not-hex")]}):
                with self.subTest(receipt=receipt), patch.object(PostgresCapture,"receipt",return_value=receipt), self.assertRaises(
                        RepoSearchError) as error:
                    local_search(None)("openai-euler","query",1)
                self.assertEqual(error.exception.code,"BLOCKED_PROJECTION_INTEGRITY")

    def test_unavailable_has_no_generation_claim(self):
        with patch("runtime_postgres.connection_factory"), patch("runtime_postgres.discovered_reader"), patch(
                "theseus_repo_search.cli.agent_search_payload",return_value={"status":"UNAVAILABLE"}):
            result=local_search(None)("openai-euler","query",1)
        self.assertNotIn("generation_id",result)
