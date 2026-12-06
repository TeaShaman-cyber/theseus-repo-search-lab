"""Offline contracts for the one-workflow GitHub OIDC Preview smoke."""

import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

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


class OidcTokenTests(unittest.TestCase):
    def test_requests_exact_audience_and_returns_short_lived_token(self):
        response = FakeResponse(
            json.dumps({"value": "header.payload.signature"}).encode()
        )
        opener = unittest.mock.Mock()
        opener.open.return_value = response
        with patch.object(
            smoke.urllib.request, "build_opener", return_value=opener
        ) as build_opener:
            token = smoke.fetch_github_oidc_token(
                "https://pipelines.actions.githubusercontent.com/request?api-version=2",
                "runner-request-token",
            )

        self.assertEqual(token, "header.payload.signature")
        self.assertIsInstance(build_opener.call_args.args[0], smoke.NoRedirect)
        request = opener.open.call_args.args[0]
        self.assertIn(
            "audience=https%3A%2F%2Fgithub.com%2FTeaShaman-cyber", request.full_url
        )
        self.assertEqual(
            request.get_header("Authorization"), "Bearer runner-request-token"
        )

    def test_non_github_endpoint_is_rejected_before_request(self):
        with (
            patch.object(smoke.urllib.request, "build_opener") as build_opener,
            self.assertRaisesRegex(smoke.SmokeFailure, "GITHUB_OIDC_ENDPOINT_INVALID"),
        ):
            smoke.fetch_github_oidc_token(
                "https://attacker.example/token", "request-token"
            )
        build_opener.assert_not_called()

    def test_non_jwt_value_is_rejected(self):
        response = FakeResponse(b'{"value":"not-a-jwt"}')
        opener = unittest.mock.Mock()
        opener.open.return_value = response
        with (
            patch.object(smoke.urllib.request, "build_opener", return_value=opener),
            self.assertRaisesRegex(smoke.SmokeFailure, "GITHUB_OIDC_TOKEN_INVALID"),
        ):
            smoke.fetch_github_oidc_token(
                "https://pipelines.actions.githubusercontent.com/request",
                "request-token",
            )

    def test_oidc_request_failure_is_sanitized(self):
        opener = unittest.mock.Mock()
        opener.open.side_effect = OSError("private request token must not appear")
        with (
            patch.object(smoke.urllib.request, "build_opener", return_value=opener),
            self.assertRaisesRegex(
                smoke.SmokeFailure, "GITHUB_OIDC_TOKEN_REQUEST_FAILED"
            ),
        ):
            smoke.fetch_github_oidc_token(
                "https://pipelines.actions.githubusercontent.com/request",
                "request-token",
            )

    def test_missing_token_value_fails_closed(self):
        response = FakeResponse(b'{"count": 0}')
        opener = unittest.mock.Mock()
        opener.open.return_value = response
        with (
            patch.object(smoke.urllib.request, "build_opener", return_value=opener),
            self.assertRaisesRegex(smoke.SmokeFailure, "GITHUB_OIDC_TOKEN_INVALID"),
        ):
            smoke.fetch_github_oidc_token(
                "https://pipelines.actions.githubusercontent.com/request",
                "request-token",
            )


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

    def test_accepts_exact_kusto_backed_graph_query_and_receipt(self):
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

    def test_revision_mismatch_fails(self):
        record = {**self.record, "cli_revision": "c" * 40}
        client = FakePreviewClient(self.graph, record)
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_REVISION_MISMATCH"):
            smoke.verify_authenticated_preview(client)

    def test_missing_request_receipt_fails_closed(self):
        client = FakePreviewClient(self.graph, None)
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_RECEIPT_MISSING"):
            smoke.verify_authenticated_preview(client)

    def test_trace_or_runtime_mismatch_fails(self):
        record = {**self.record, "runtime": "local"}
        client = FakePreviewClient(self.graph, record)
        with self.assertRaisesRegex(smoke.SmokeFailure, "PREVIEW_RECEIPT_MISMATCH"):
            smoke.verify_authenticated_preview(client)


class AnonymousProtectionTests(unittest.TestCase):
    def test_anonymous_mcp_redirect_is_required(self):
        class RedirectingOpener:
            def open(self, request, timeout):
                raise HTTPError(request.full_url, 302, "Found", {}, None)

        self.assertEqual(
            smoke.verify_anonymous_denial(
                "https://preview.example/mcp", RedirectingOpener()
            ),
            302,
        )

    def test_anonymous_probe_transport_failure_is_sanitized(self):
        class BrokenOpener:
            def open(self, request, timeout):
                raise OSError("private transport detail")

        with self.assertRaisesRegex(smoke.SmokeFailure, "ANONYMOUS_PROBE_FAILED"):
            smoke.verify_anonymous_denial("https://preview.example/mcp", BrokenOpener())

    def test_anonymous_success_is_rejected(self):
        class OpenOpener:
            def open(self, request, timeout):
                return FakeResponse(b"{}", status=200)

        with self.assertRaisesRegex(smoke.SmokeFailure, "ANONYMOUS_ACCESS_NOT_BLOCKED"):
            smoke.verify_anonymous_denial("https://preview.example/mcp", OpenOpener())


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
        token = "header.payload.signature"
        receipt = {"status": "VERIFIED", "revision": smoke.EXPECTED_REVISION}
        with (
            patch.dict(smoke.os.environ, self.env, clear=True),
            patch.object(smoke, "fetch_github_oidc_token", return_value=token) as fetch,
            patch.object(
                smoke, "verify_anonymous_denial", return_value=302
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
        rpc.assert_called_once_with(smoke.PREVIEW_URL, token)
        verify.assert_called_once_with(rpc.return_value)
        output.assert_any_call("::add-mask::" + token, flush=True)
        printed = output.call_args.args[0]
        payload = json.loads(printed)
        self.assertEqual(payload["anonymous_status"], 302)
        self.assertEqual(
            payload["preview_host"],
            "theseus-repo-search-preview-o3e73m8nd-semyon-s-nakama.vercel.app",
        )
        self.assertNotIn(token, printed)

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
