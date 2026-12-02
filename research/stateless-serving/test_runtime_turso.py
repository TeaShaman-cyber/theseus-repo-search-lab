"""Synthetic rotating reader witness: no credentials or real network."""
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase
from unittest.mock import patch, Mock
from urllib.parse import parse_qs

from runtime_turso import request_vault_reader
from test_runtime_federation import CATALOG, ITEM
from test_runtime_kusto import ENV, HEADERS
from theseus_repo_search.errors import RepoSearchError

CONFIG = {**ENV, "REPO_SEARCH_TURSO_KEY_VAULT_NAME": "fixture-vault"}
URL = "https://fixture-vault.vault.azure.net/secrets/repo-search-turso-read-token"
TOKEN = {"token_type": "Bearer", "access_token": "fixture-vault-access"}


def secret(value):
    return {"id": URL + "/" + "a" * 32, "value": value,
            "attributes": {"enabled": True, "exp": 4102444800}}


class VaultReaderTests(TestCase):
    def test_lazy_latest_secret_and_one_fetch_across_workers(self):
        with patch("runtime_turso.request_json", side_effect=[TOKEN, secret("fixture-reader")]) as send, \
             patch("runtime_turso.TursoGroupReader") as factory:
            reader = request_vault_reader(CATALOG, CONFIG, HEADERS)
            send.assert_not_called()
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(reader, [ITEM] * 16))
            self.assertEqual(send.call_count, 2)
            exchange, get = [c.args[0] for c in send.call_args_list]
            self.assertEqual(parse_qs(exchange.data.decode())["scope"], ["https://vault.azure.net/.default"])
            self.assertEqual(get.full_url, URL + "?api-version=2025-07-01")
            self.assertEqual(get.get_method(), "GET")
            self.assertEqual(factory.call_args.kwargs["token"], "fixture-reader")
            self.assertEqual(results, [factory.return_value.return_value] * 16)
            self.assertTrue(all(not c.kwargs["follow_redirects"] for c in send.call_args_list))

    def test_new_request_observes_rotated_secret(self):
        with patch("runtime_turso.request_json", side_effect=[TOKEN, secret("first"), TOKEN, secret("second")]), \
             patch("runtime_turso.TursoGroupReader") as factory:
            request_vault_reader(CATALOG, CONFIG, HEADERS)(ITEM)
            request_vault_reader(CATALOG, CONFIG, HEADERS)(ITEM)
            self.assertEqual([c.kwargs["token"] for c in factory.call_args_list], ["first", "second"])

    def test_non_preview_and_invalid_vault_fail_without_io(self):
        for config in ({**CONFIG, "VERCEL_ENV":"development"},
                       {**CONFIG,"REPO_SEARCH_TURSO_KEY_VAULT_NAME":"wrong.example.com"},
                       {**CONFIG,"REPO_SEARCH_TURSO_KEY_VAULT_NAME":""}):
            with self.subTest(config=config), patch("runtime_turso.request_json") as send:
                reader = request_vault_reader(CATALOG, config, HEADERS)
                with self.assertRaises(RepoSearchError) as err:
                    reader(ITEM)
                self.assertEqual(err.exception.code, "UNAVAILABLE_TURSO_AUTH")
                send.assert_not_called()

    def test_failure_is_latched_for_request(self):
        with patch("runtime_turso.request_json", side_effect=RepoSearchError("UNAVAILABLE_TURSO_AUTH", "denied")) as send:
            reader = request_vault_reader(CATALOG, CONFIG, HEADERS)
            for _ in range(3):
                with self.assertRaises(RepoSearchError):
                    reader(ITEM)
            send.assert_called_once()

    def test_disabled_expired_malformed_or_wrong_secret_is_not_used(self):
        for response in ({}, {**secret("value"), "attributes":{"enabled":False,"exp":4102444800}},
                         {**secret("value"), "attributes":{"enabled":True,"exp":1}},
                         {**secret("value"), "id":"https://other-vault.vault.azure.net/secrets/unrelated/"+"a"*32},
                         secret("not a token")):
            with self.subTest(response=response), patch("runtime_turso.request_json", side_effect=[TOKEN,response]), \
                 patch("runtime_turso.TursoGroupReader") as factory:
                with self.assertRaises(RepoSearchError):
                    request_vault_reader(CATALOG, CONFIG, HEADERS)(ITEM)
                factory.assert_not_called()

    def test_explicit_vault_mode_does_not_fall_back_to_old_reader(self):
        from runtime_federation import request_federation
        from federation_tools import Federation
        base = Federation(CATALOG, Mock())
        with patch("runtime_federation.request_vault_reader") as factory:
            selected = request_federation(base, {**CONFIG,"REPO_SEARCH_TURSO_SECRET_SOURCE":"key-vault"}, HEADERS)
        self.assertIs(selected.reader, factory.return_value)
        base.reader.assert_not_called()

    def test_request_captures_identity_and_vault_configuration(self):
        env = dict(CONFIG)
        headers = list(HEADERS)
        with patch("runtime_turso.request_json", side_effect=[TOKEN, secret("fixture-reader")]) as send, \
             patch("runtime_turso.TursoGroupReader"):
            reader = request_vault_reader(CATALOG, env, headers)
            env["REPO_SEARCH_TURSO_KEY_VAULT_NAME"] = "other-vault"
            headers[:] = [(b"x-vercel-oidc-token", b"other.fixture.signature")]
            reader(ITEM)
        exchange, get = [c.args[0] for c in send.call_args_list]
        self.assertEqual(parse_qs(exchange.data.decode())["client_assertion"], ["fixture.assertion.signature"])
        self.assertEqual(get.full_url, URL + "?api-version=2025-07-01")

    def test_configured_vault_mode_does_not_load_static_token(self):
        import tempfile
        from pathlib import Path
        from runtime_federation import configured_federation
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "graphs").mkdir()
            with patch("runtime_federation.load_accepted_catalog",return_value=CATALOG), \
                 patch("runtime_federation.GraphBundle"), patch("runtime_federation.TursoGroupReader") as factory:
                configured_federation(root, {**CONFIG,"REPO_SEARCH_TURSO_SECRET_SOURCE":"key-vault",
                                             "REPO_SEARCH_TURSO_READ_TOKEN":"stale-fixture"})
            factory.assert_not_called()
