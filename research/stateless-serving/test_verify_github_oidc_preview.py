"""Offline contracts for the one-workflow GitHub OIDC Preview smoke."""

import copy
import json
import unittest
import urllib.parse
from unittest.mock import patch

import verify_github_oidc_preview as smoke


class FakeResponse:
    def __init__(self, body, status=200):
        self.body = body
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit=-1):
        return self.body[:limit]


class FakeConnection:
    def __init__(self, response, request_error=None):
        self.response = response
        self.request_error = request_error
        self.request_args = None
        self.closed = False

    def request(self, method, path, body=None, headers=None):
        if self.request_error:
            raise self.request_error
        self.request_args = (method, path, body, headers)

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


def vercel_protection_body(url):
    callback = (
        "https://vercel.com/sso-api?url="
        + urllib.parse.quote(url, safe="")
        + "&nonce=fixture-nonce"
    )
    return json.dumps(
        {
            "error": {"message": "Protected deployment", "code": "401"},
            "protection": {
                "vercel_auth_callback": callback,
                "vercel_auth_enabled": True,
                "password_enabled": False,
            },
        }
    ).encode()


class OidcTokenTests(unittest.TestCase):
    def test_requests_exact_audience_and_returns_short_lived_token(self):
        response = FakeResponse(
            json.dumps({"value": "header.payload.signature"}).encode()
        )
        connection = FakeConnection(response)
        with patch.object(
            smoke.http.client, "HTTPSConnection", return_value=connection
        ) as https_connection:
            oidc_jwt = smoke.fetch_github_oidc_token(
                "https://pipelines.actions.githubusercontent.com/request?api-version=2",
                "runner-request-token",
            )

        self.assertEqual(oidc_jwt, "header.payload.signature")
        https_connection.assert_called_once_with(
            "pipelines.actions.githubusercontent.com", port=443, timeout=10
        )
        method, path, body, headers = connection.request_args
        self.assertEqual(method, "GET")
        self.assertIsNone(body)
        self.assertIn("audience=https%3A%2F%2Fgithub.com%2FTeaShaman-cyber", path)
        self.assertEqual(headers["Authorization"], "Bearer runner-request-token")
        self.assertTrue(connection.closed)

    def test_non_github_endpoint_is_rejected_before_request(self):
        with (
            patch.object(smoke.http.client, "HTTPSConnection") as https_connection,
            self.assertRaisesRegex(smoke.SmokeFailure, "GITHUB_OIDC_ENDPOINT_INVALID"),
        ):
            smoke.fetch_github_oidc_token(
                "https://attacker.example/token", "request-token"
            )
        https_connection.assert_not_called()

    def test_non_jwt_value_is_rejected(self):
        connection = FakeConnection(FakeResponse(b'{"value":"not-a-jwt"}'))
        with (
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(smoke.SmokeFailure, "GITHUB_OIDC_TOKEN_INVALID"),
        ):
            smoke.fetch_github_oidc_token(
                "https://pipelines.actions.githubusercontent.com/request",
                "request-token",
            )

    def test_oversized_oidc_response_fails_closed(self):
        connection = FakeConnection(FakeResponse(b"x" * 65537))
        with (
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(
                smoke.SmokeFailure, "GITHUB_OIDC_TOKEN_RESPONSE_TOO_LARGE"
            ),
        ):
            smoke.fetch_github_oidc_token(
                "https://pipelines.actions.githubusercontent.com/request",
                "request-token",
            )

    def test_oversized_jwt_fails_closed(self):
        oversized_jwt_fixture = "a" * 10923 + "." + "b" * 10923 + "." + "c" * 10923
        response = FakeResponse(json.dumps({"value": oversized_jwt_fixture}).encode())
        connection = FakeConnection(response)
        with (
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(smoke.SmokeFailure, "GITHUB_OIDC_TOKEN_INVALID"),
        ):
            smoke.fetch_github_oidc_token(
                "https://pipelines.actions.githubusercontent.com/request",
                "request-token",
            )

    def test_oidc_request_failure_is_sanitized(self):
        connection = FakeConnection(
            None, request_error=OSError("private request token")
        )
        with (
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(
                smoke.SmokeFailure, "GITHUB_OIDC_TOKEN_REQUEST_FAILED"
            ),
        ):
            smoke.fetch_github_oidc_token(
                "https://pipelines.actions.githubusercontent.com/request",
                "request-token",
            )
        self.assertTrue(connection.closed)

    def test_missing_token_value_fails_closed(self):
        connection = FakeConnection(FakeResponse(b'{"count": 0}'))
        with (
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(smoke.SmokeFailure, "GITHUB_OIDC_TOKEN_INVALID"),
        ):
            smoke.fetch_github_oidc_token(
                "https://pipelines.actions.githubusercontent.com/request",
                "request-token",
            )


class HttpsRequestValidationTests(unittest.TestCase):
    def test_non_https_port_userinfo_and_fragment_are_rejected_before_connect(self):
        userinfo_netloc = "user" + ":" + "pw" + "@" + "example.test"
        urls = [
            urllib.parse.urlunsplit(("http", "example.test", "/path", "", "")),
            "https://example.test:8443/path",
            urllib.parse.urlunsplit(("https", userinfo_netloc, "/path", "", "")),
            "https://example.test/path#fragment",
        ]
        for url in urls:
            with (
                self.subTest(url=url),
                patch.object(smoke.http.client, "HTTPSConnection") as connection,
                self.assertRaisesRegex(smoke.SmokeFailure, "HTTPS_TARGET_INVALID"),
            ):
                smoke._request_https(
                    url, "GET", {}, allowed_host_suffixes=("example.test",)
                )
            connection.assert_not_called()

    def test_host_outside_allowlist_is_rejected_before_connect(self):
        with (
            patch.object(smoke.http.client, "HTTPSConnection") as connection,
            self.assertRaisesRegex(smoke.SmokeFailure, "HTTPS_TARGET_INVALID"),
        ):
            smoke._request_https(
                "https://not-vercel.example/mcp",
                "POST",
                {},
                allowed_host_suffixes=("vercel.app",),
            )
        connection.assert_not_called()


class WorkflowScopeTests(unittest.TestCase):
    def test_only_exact_repository_main_dispatch_is_accepted(self):
        smoke.validate_workflow_context(
            "TeaShaman-cyber/theseus-repo-search-lab",
            "refs/heads/main",
            "workflow_dispatch",
            smoke.WORKFLOW_REF,
            smoke.REPOSITORY_ID,
            smoke.REPOSITORY_OWNER_ID,
        )

    def test_other_repository_branch_or_event_is_rejected(self):
        base = (
            "TeaShaman-cyber/theseus-repo-search-lab",
            "refs/heads/main",
            "workflow_dispatch",
            smoke.WORKFLOW_REF,
            smoke.REPOSITORY_ID,
            smoke.REPOSITORY_OWNER_ID,
        )
        cases = [
            ("other/repo", *base[1:]),
            (base[0], "refs/heads/feature", *base[2:]),
            (base[0], base[1], "pull_request", *base[3:]),
            (*base[:3], "other/workflow.yml@refs/heads/main", *base[4:]),
            (*base[:4], "0", base[5]),
            (*base[:5], "0"),
        ]
        for values in cases:
            with (
                self.subTest(values=values),
                self.assertRaisesRegex(smoke.SmokeFailure, "WORKFLOW_SCOPE_MISMATCH"),
            ):
                smoke.validate_workflow_context(*values)


class FakePreviewClient:
    def __init__(self, graph, record, tools=None):
        self.graph = graph
        self.record = record
        self.tools = tools or ("repo_graph_search", "repo_request_get")
        self.calls = []

    def initialize(self, name):
        self.calls.append(("initialize", name))
        return {"protocolVersion": "2025-11-25"}

    def rpc(self, method, params):
        self.calls.append((method, params))
        if method != "tools/list" or params:
            raise AssertionError("unexpected RPC")
        return {"tools": [{"name": name} for name in self.tools]}

    def call(self, name, args):
        self.calls.append((name, args))
        if name == "repo_graph_search":
            return self.graph
        if name == "repo_request_get":
            return {"record": self.record}
        raise AssertionError("unexpected tool")


class PreviewAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.revision = "5a518ae17d0db704dbf5c13eb2a844508ac506bf"
        self.trace = "a" * 32
        self.request_ref = "b" * 32
        self.graph = {
            "status": "FOUND",
            "graph_status": "FOUND",
            "graphs": [{"nodes": [{"name": "fixture"}]}],
            "graph_unavailable": False,
            "searched_corpora": 1,
            "unavailable_corpora": 0,
            "journal_status": "RECORDED",
            "request_ref": self.request_ref,
            "trace_id": self.trace,
        }
        self.record = {
            "cli_revision": self.revision,
            "trace_id": self.trace,
            "runtime": "federated-preview",
        }

    def test_accepts_exact_graph_query_and_request_receipt(self):
        client = FakePreviewClient(self.graph, self.record)
        receipt = smoke.verify_authenticated_preview(client)

        self.assertEqual(receipt["status"], "VERIFIED")
        self.assertEqual(receipt["revision"], self.revision)
        self.assertEqual(receipt["request_ref"], self.request_ref)
        self.assertEqual(receipt["trace_id"], self.trace)
        self.assertEqual(
            [call[0] for call in client.calls],
            ["initialize", "tools/list", "repo_graph_search", "repo_request_get"],
        )
        graph_args = next(
            args for name, args in client.calls if name == "repo_graph_search"
        )
        self.assertEqual(
            graph_args,
            {
                "source_id": "theseus-digamma",
                "query": smoke.QUERY,
                "mode": "evidence",
                "limit": 5,
                "depth": 1,
                "graph_limit": 30,
            },
        )

    def test_missing_graph_tool_fails_before_query(self):
        client = FakePreviewClient(self.graph, self.record, tools=("repo_request_get",))
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_TOOLSET_MISMATCH"):
            smoke.verify_authenticated_preview(client)
        self.assertEqual(
            [call[0] for call in client.calls], ["initialize", "tools/list"]
        )

    def test_degraded_or_unavailable_graph_fails(self):
        graph = {**self.graph, "graph_status": "UNAVAILABLE", "graph_unavailable": True}
        client = FakePreviewClient(graph, self.record)
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_GRAPH_NOT_QUALIFIED"):
            smoke.verify_authenticated_preview(client)

    def test_found_graph_with_empty_graphs_fails(self):
        graph = {**self.graph, "graphs": []}
        client = FakePreviewClient(graph, self.record)
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_GRAPH_NOT_QUALIFIED"):
            smoke.verify_authenticated_preview(client)

    def test_revision_mismatch_fails(self):
        record = {**self.record, "cli_revision": "c" * 40}
        client = FakePreviewClient(self.graph, record)
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_REVISION_MISMATCH"):
            smoke.verify_authenticated_preview(client)

    def test_found_graph_with_unavailable_corpus_fails(self):
        graph = {**self.graph, "unavailable_corpora": 1}
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_GRAPH_NOT_QUALIFIED"):
            smoke.verify_authenticated_preview(FakePreviewClient(graph, self.record))

    def test_more_than_one_searched_corpus_fails(self):
        graph = {**self.graph, "searched_corpora": 2}
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_GRAPH_NOT_QUALIFIED"):
            smoke.verify_authenticated_preview(FakePreviewClient(graph, self.record))

    def test_zero_searched_corpora_fails(self):
        graph = {**self.graph, "searched_corpora": 0}
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_GRAPH_NOT_QUALIFIED"):
            smoke.verify_authenticated_preview(FakePreviewClient(graph, self.record))

    def test_unrecorded_journal_fails(self):
        graph = {**self.graph, "journal_status": "NOT_RECORDED"}
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_GRAPH_NOT_QUALIFIED"):
            smoke.verify_authenticated_preview(FakePreviewClient(graph, self.record))

    def test_malformed_trace_id_fails(self):
        graph = {**self.graph, "trace_id": "not-a-trace"}
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_GRAPH_NOT_QUALIFIED"):
            smoke.verify_authenticated_preview(FakePreviewClient(graph, self.record))

    def test_missing_request_receipt_fails_closed(self):
        client = FakePreviewClient(self.graph, None)
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_RECEIPT_MISSING"):
            smoke.verify_authenticated_preview(client)

    def test_trace_or_runtime_mismatch_fails(self):
        record = {**self.record, "runtime": "local"}
        client = FakePreviewClient(self.graph, record)
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_RECEIPT_MISMATCH"):
            smoke.verify_authenticated_preview(client)

    def test_trace_id_mismatch_fails_even_when_revision_and_runtime_match(self):
        record = {**self.record, "trace_id": "c" * 32}
        client = FakePreviewClient(self.graph, record)
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_RECEIPT_MISMATCH"):
            smoke.verify_authenticated_preview(client)

    def test_missing_request_ref_fails_before_receipt_lookup(self):
        graph = {**self.graph, "request_ref": ""}
        client = FakePreviewClient(graph, self.record)
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_GRAPH_NOT_QUALIFIED"):
            smoke.verify_authenticated_preview(client)
        self.assertNotIn("repo_request_get", [call[0] for call in client.calls])


class AnonymousProtectionTests(unittest.TestCase):
    def assert_rejected_protection_payload(self, preview_url, payload):
        connection = FakeConnection(
            FakeResponse(json.dumps(payload).encode(), status=401)
        )
        with (
            patch.object(smoke, "PREVIEW_URL", preview_url),
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(
                smoke.SmokeFailure, "ANONYMOUS_PROTECTION_SIGNAL_MISSING"
            ),
        ):
            smoke.verify_anonymous_denial()

    def test_each_vercel_protection_gate_fails_closed(self):
        preview_url = "https://preview.vercel.app/mcp"
        base = json.loads(vercel_protection_body(preview_url))
        cases = []
        payload = copy.deepcopy(base)
        payload["protection"]["vercel_auth_enabled"] = False
        cases.append(("vercel auth disabled", payload))
        payload = copy.deepcopy(base)
        payload["protection"]["password_enabled"] = True
        cases.append(("password protection enabled", payload))
        payload = copy.deepcopy(base)
        payload["error"]["code"] = "403"
        cases.append(("wrong error code", payload))
        payload = copy.deepcopy(base)
        payload["error"]["message"] = "Different response"
        cases.append(("wrong error message", payload))
        payload = copy.deepcopy(base)
        payload["protection"]["vercel_auth_callback"] = (
            "https://not-vercel.example/sso-api?url="
            + urllib.parse.quote(preview_url, safe="")
        )
        cases.append(("wrong callback host", payload))
        payload = copy.deepcopy(base)
        payload["protection"]["vercel_auth_callback"] = (
            "https://vercel.com/not-sso?url=" + urllib.parse.quote(preview_url, safe="")
        )
        cases.append(("wrong callback path", payload))
        payload = copy.deepcopy(base)
        payload["protection"]["vercel_auth_callback"] = (
            "https://vercel.com/sso-api?url="
            + urllib.parse.quote("https://other.vercel.app/mcp", safe="")
        )
        cases.append(("wrong callback target", payload))
        for label, payload in cases:
            with self.subTest(gate=label):
                self.assert_rejected_protection_payload(preview_url, payload)

    def test_anonymous_vercel_protection_envelope_is_required(self):
        preview_url = "https://preview.vercel.app/mcp"
        connection = FakeConnection(
            FakeResponse(vercel_protection_body(preview_url), status=401)
        )
        with (
            patch.object(smoke, "PREVIEW_URL", preview_url),
            patch.object(
                smoke.http.client, "HTTPSConnection", return_value=connection
            ) as https_connection,
        ):
            self.assertEqual(smoke.verify_anonymous_denial(), 401)

        https_connection.assert_called_once_with(
            "preview.vercel.app", port=443, timeout=12
        )
        method, path, body, headers = connection.request_args
        self.assertEqual(method, "POST")
        self.assertEqual(path, "/mcp")
        self.assertIn("jsonrpc", body.decode())
        self.assertNotIn("Authorization", headers)
        self.assertTrue(connection.closed)

    def test_anonymous_non_https_target_fails_closed(self):
        with (
            patch.object(smoke, "PREVIEW_URL", "file:///tmp/anything"),
            self.assertRaisesRegex(smoke.SmokeFailure, "ANONYMOUS_TARGET_INVALID"),
        ):
            smoke.verify_anonymous_denial()

    def test_anonymous_probe_transport_failure_is_sanitized(self):
        connection = FakeConnection(
            None, request_error=OSError("private transport detail")
        )
        with (
            patch.object(smoke, "PREVIEW_URL", "https://preview.vercel.app/mcp"),
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(smoke.SmokeFailure, "ANONYMOUS_PROBE_FAILED"),
        ):
            smoke.verify_anonymous_denial()
        self.assertTrue(connection.closed)

    def test_anonymous_non_401_redirect_is_rejected(self):
        preview_url = "https://preview.vercel.app/mcp"
        connection = FakeConnection(
            FakeResponse(vercel_protection_body(preview_url), status=302)
        )
        with (
            patch.object(smoke, "PREVIEW_URL", preview_url),
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(smoke.SmokeFailure, "ANONYMOUS_ACCESS_NOT_BLOCKED"),
        ):
            smoke.verify_anonymous_denial()

    def test_anonymous_success_is_rejected(self):
        preview_url = "https://preview.vercel.app/mcp"
        connection = FakeConnection(
            FakeResponse(vercel_protection_body(preview_url), status=200)
        )
        with (
            patch.object(smoke, "PREVIEW_URL", preview_url),
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(smoke.SmokeFailure, "ANONYMOUS_ACCESS_NOT_BLOCKED"),
        ):
            smoke.verify_anonymous_denial()

    def test_anonymous_response_larger_than_bound_fails(self):
        connection = FakeConnection(FakeResponse(b"x" * 4097, status=401))
        with (
            patch.object(smoke, "PREVIEW_URL", "https://preview.vercel.app/mcp"),
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(
                smoke.SmokeFailure, "ANONYMOUS_PROBE_RESPONSE_TOO_LARGE"
            ),
        ):
            smoke.verify_anonymous_denial()

    def test_missing_vercel_protection_signal_fails(self):
        connection = FakeConnection(
            FakeResponse(json.dumps({"error": {"code": "401"}}).encode(), status=401)
        )
        with (
            patch.object(smoke, "PREVIEW_URL", "https://preview.vercel.app/mcp"),
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(
                smoke.SmokeFailure, "ANONYMOUS_PROTECTION_SIGNAL_MISSING"
            ),
        ):
            smoke.verify_anonymous_denial()

    def test_non_string_callback_fails_with_stable_signal(self):
        preview_url = "https://preview.vercel.app/mcp"
        payload = json.loads(vercel_protection_body(preview_url))
        payload["protection"]["vercel_auth_callback"] = ["not-a-url"]
        connection = FakeConnection(
            FakeResponse(json.dumps(payload).encode(), status=401)
        )
        with (
            patch.object(smoke, "PREVIEW_URL", preview_url),
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(
                smoke.SmokeFailure, "ANONYMOUS_PROTECTION_SIGNAL_MISSING"
            ),
        ):
            smoke.verify_anonymous_denial()

    def test_malformed_callback_fails_with_stable_signal(self):
        preview_url = "https://preview.vercel.app/mcp"
        payload = json.loads(vercel_protection_body(preview_url))
        payload["protection"]["vercel_auth_callback"] = "https://[broken"
        connection = FakeConnection(
            FakeResponse(json.dumps(payload).encode(), status=401)
        )
        with (
            patch.object(smoke, "PREVIEW_URL", preview_url),
            patch.object(smoke.http.client, "HTTPSConnection", return_value=connection),
            self.assertRaisesRegex(
                smoke.SmokeFailure, "ANONYMOUS_PROTECTION_SIGNAL_MISSING"
            ),
        ):
            smoke.verify_anonymous_denial()


class MainWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.env = {
            "GITHUB_REPOSITORY": smoke.REPOSITORY,
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_WORKFLOW_REF": smoke.WORKFLOW_REF,
            "GITHUB_REPOSITORY_ID": smoke.REPOSITORY_ID,
            "GITHUB_REPOSITORY_OWNER_ID": smoke.REPOSITORY_OWNER_ID,
            "ACTIONS_ID_TOKEN_REQUEST_URL": "https://pipelines.actions.githubusercontent.com/request",
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "runner-request-token",
        }

    def test_main_masks_short_lived_token_and_prints_sanitized_receipt(self):
        oidc_jwt_fixture = "header.payload.signature"
        receipt = {"status": "VERIFIED", "revision": smoke.EXPECTED_REVISION}
        with (
            patch.dict(smoke.os.environ, self.env, clear=True),
            patch.object(
                smoke, "fetch_github_oidc_token", return_value=oidc_jwt_fixture
            ) as fetch,
            patch.object(
                smoke, "verify_anonymous_denial", return_value=401
            ) as anonymous,
            patch.object(smoke, "PreviewRPC") as rpc,
            patch.object(
                smoke, "verify_authenticated_preview", return_value=receipt
            ) as verify,
            patch("builtins.print") as output,
        ):
            smoke.main()

        fetch.assert_called_once_with(
            self.env["ACTIONS_ID_TOKEN_REQUEST_URL"],
            self.env["ACTIONS_ID_TOKEN_REQUEST_TOKEN"],
        )
        anonymous.assert_called_once_with()
        rpc.assert_called_once_with(smoke.PREVIEW_URL, oidc_jwt_fixture)
        verify.assert_called_once_with(rpc.return_value)
        output.assert_any_call("::add-mask::" + oidc_jwt_fixture, flush=True)
        printed = output.call_args.args[0]
        payload = json.loads(printed)
        self.assertEqual(payload["anonymous_status"], 401)
        self.assertEqual(
            payload["preview_host"],
            "theseus-repo-search-preview-o3e73m8nd-semyon-s-nakama.vercel.app",
        )
        self.assertNotIn(oidc_jwt_fixture, printed)

    def test_main_rejects_wrong_ref_before_requesting_token(self):
        env = {**self.env, "GITHUB_REF": "refs/heads/feature"}
        with (
            patch.dict(smoke.os.environ, env, clear=True),
            patch.object(smoke, "fetch_github_oidc_token") as fetch,
            self.assertRaisesRegex(smoke.SmokeFailure, "WORKFLOW_SCOPE_MISMATCH"),
        ):
            smoke.main()
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
