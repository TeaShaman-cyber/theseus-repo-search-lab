import asyncio
import hashlib
import json
import threading
import unittest
from unittest.mock import Mock

from reserve_api import make_app
from starlette.testclient import TestClient

TOKEN = "fixture-token"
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
