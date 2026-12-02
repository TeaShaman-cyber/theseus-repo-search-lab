"""Synthetic request-scoped OIDC contract; no real identities or network."""
import unittest
from urllib.parse import parse_qs
from unittest.mock import patch
from runtime_kusto import request_graph_client
from theseus_repo_search.errors import RepoSearchError

ENV = {"VERCEL_ENV": "preview",
       "REPO_SEARCH_KUSTO_TENANT_ID": "11111111-1111-1111-1111-111111111111",
       "REPO_SEARCH_KUSTO_CLIENT_ID": "22222222-2222-2222-2222-222222222222"}
HEADERS = [(b"x-vercel-oidc-token", b"fixture.assertion.signature")]


class RequestGraphTests(unittest.TestCase):
    def test_lazy_exchange_for_fixed_resource_and_database(self):
        with patch("runtime_kusto.request_json", return_value={"access_token": "fixture-reader", "token_type": "Bearer"}) as send:
            factory = request_graph_client(ENV, HEADERS)
            send.assert_not_called()
            client = factory()
        req = send.call_args.args[0]
        self.assertEqual(req.full_url, "https://login.microsoftonline.com/" + ENV["REPO_SEARCH_KUSTO_TENANT_ID"] + "/oauth2/v2.0/token")
        self.assertEqual(parse_qs(req.data.decode()), {
            "client_id": [ENV["REPO_SEARCH_KUSTO_CLIENT_ID"]],
            "grant_type": ["client_credentials"],
            "scope": ["https://kusto.kusto.windows.net/.default"],
            "client_assertion_type": ["urn:ietf:params:oauth:client-assertion-type:jwt-bearer"],
            "client_assertion": ["fixture.assertion.signature"]})
        self.assertFalse(send.call_args.kwargs["follow_redirects"])
        self.assertEqual(send.call_args.kwargs["timeout"], 8)
        self.assertEqual(client.database, "repository_search")

    def test_missing_or_ambiguous_request_identity_fails_closed(self):
        cases = [(ENV, []), (ENV, HEADERS + HEADERS),
                 ({**ENV, "VERCEL_ENV": "production"}, HEADERS),
                 ({**ENV, "REPO_SEARCH_KUSTO_CLIENT_ID": "bad/path"}, HEADERS),
                 ({}, HEADERS), (ENV, [(b"x-vercel-oidc-token", b"not valid")])]
        with patch("runtime_kusto.request_json") as send:
            for env, headers in cases:
                with self.subTest(env=env, headers=len(headers)):
                    with self.assertRaises(RepoSearchError) as caught:
                        request_graph_client(env, headers)()
                    self.assertEqual(caught.exception.code, "UNAVAILABLE_KUSTO_AUTH")
            send.assert_not_called()

    def test_failed_or_malformed_exchange_does_not_create_client(self):
        with patch("runtime_kusto.request_json", return_value={"access_token": "secret", "token_type": "unexpected"}):
            with self.assertRaises(RepoSearchError) as caught:
                request_graph_client(ENV, HEADERS)()
            self.assertEqual(caught.exception.code, "UNAVAILABLE_KUSTO_AUTH")
            self.assertNotIn("secret", str(caught.exception))

    def test_request_assertions_are_not_shared(self):
        with patch("runtime_kusto.request_json", return_value={"access_token": "fixture-reader", "token_type": "Bearer"}) as send:
            one = request_graph_client(ENV, HEADERS)
            two = request_graph_client(ENV, [(b"x-vercel-oidc-token", b"second.assertion.signature")])
            two()
            one()
        claims = [parse_qs(call.args[0].data.decode())["client_assertion"][0] for call in send.call_args_list]
        self.assertEqual(claims, ["second.assertion.signature", "fixture.assertion.signature"])


    def test_graph_factory_captures_request_identity(self):
        env = dict(ENV)
        headers = list(HEADERS)
        with patch("runtime_kusto.request_json", return_value={"access_token": "fixture-reader", "token_type": "Bearer"}) as send:
            connect = request_graph_client(env, headers)
            env["VERCEL_ENV"] = "development"
            headers[:] = [(b"x-vercel-oidc-token", b"second.assertion.signature")]
            connect()
        self.assertEqual(parse_qs(send.call_args.args[0].data.decode())["client_assertion"], ["fixture.assertion.signature"])


if __name__ == "__main__":
    unittest.main()
