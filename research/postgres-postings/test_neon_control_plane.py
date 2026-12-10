"""Offline control-plane contract: one org key resolves fixed-role shard DSNs."""
import json
import stat
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock

from hosted_materialize import LoaderFailure
from neon_control_plane import resolve_loader_uri, resolve_role_uri, write_loader_uri
from shard_plan import planned_selection, shard_config


class Response:
    def __init__(self, body, status=200):
        self.body = json.dumps(body).encode()
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, limit=-1):
        return self.body if limit < 0 else self.body[:limit]

    def getcode(self):
        return self.status


class NeonControlPlaneTests(unittest.TestCase):
    def test_selection_derives_shard_without_caller_endpoint(self):
        root = Path(__file__).resolve().parents[2]
        selection = planned_selection(root, "openai-navier-stokes")
        self.assertEqual(selection, {"shard_id": "02", "sources": ["openai-navier-stokes"]})
        batch = planned_selection(root, "shard-02")
        self.assertEqual(batch["shard_id"], "02")
        self.assertEqual(batch["sources"], ["openai-navier-stokes", "clrs-lean"])

    def test_planned_expansion_covers_at_least_55_accepted_sources(self):
        from shard_plan import SHARDS

        from theseus_repo_search.accepted_catalog import load_accepted_catalog

        root = Path(__file__).resolve().parents[2]
        accepted = {item.source_id for item in load_accepted_catalog(
            root / "producer/accepted-corpora.json").corpora}
        sources = []
        self.assertTrue({f"{i:02}" for i in range(1, 10)} <= set(SHARDS))
        for shard in SHARDS:
            selection = planned_selection(root, f"shard-{shard}")
            sources.extend(selection["sources"])
            for source in selection["sources"]:
                self.assertEqual(planned_selection(root, source),
                                 {"shard_id": shard, "sources": [source]})
        self.assertEqual(len(sources), len(set(sources)))
        self.assertGreaterEqual(len(sources), 55)
        self.assertTrue(set(sources) <= accepted)

    def test_resolver_uses_git_owned_project_branch_and_fixed_role(self):
        cfg = shard_config("02")
        uri = (
            f"postgresql://repo_search_loader:fixture@{cfg['host']}/repo_search"
            "?sslmode=require&channel_binding=require"
        )
        opener = Mock(return_value=Response({"uri": uri}))
        actual = resolve_loader_uri("02", "api-fixture", opener=opener, pause=Mock())
        self.assertEqual(actual, uri)
        request = opener.call_args.args[0]
        self.assertIn(f"/projects/{cfg['project_id']}/connection_uri?", request.full_url)
        self.assertIn("branch_id=" + cfg["branch_id"], request.full_url)
        self.assertIn("database_name=repo_search", request.full_url)
        self.assertIn("role_name=repo_search_loader", request.full_url)
        self.assertIn("pooled=false", request.full_url)
        self.assertEqual(request.headers["Authorization"], "Bearer api-fixture")
        self.assertNotIn("api-fixture", request.full_url)

    def test_resolver_can_request_fixed_remote_reader_role(self):
        cfg = shard_config("02")
        uri = (
            f"postgresql://repo_search_reader:fixture@{cfg['host']}/repo_search"
            "?sslmode=require&channel_binding=require"
        )
        opener = Mock(return_value=Response({"uri": uri}))
        actual = resolve_role_uri(
            "02", "api-fixture", "repo_search_reader", opener=opener, pause=Mock()
        )
        self.assertEqual(actual, uri)
        request = opener.call_args.args[0]
        self.assertIn("role_name=repo_search_reader", request.full_url)
        gateway = shard_config("01")
        owner_uri = (
            f"postgresql://repo_search_owner:fixture@{gateway['host']}/repo_search"
            "?sslmode=require&channel_binding=require"
        )
        self.assertEqual(
            resolve_role_uri(
                "01", "api-fixture", "repo_search_owner",
                opener=Mock(return_value=Response({"uri": owner_uri})), pause=Mock()
            ),
            owner_uri,
        )
        with self.assertRaises(LoaderFailure):
            resolve_role_uri(
                "02", "api-fixture", "repo_search_writer",
                opener=Mock(return_value=Response({"uri": uri})), pause=Mock()
            )

    def test_resolver_rejects_wrong_role_host_and_malformed_response(self):
        cfg = shard_config("02")
        cases = (
            {"uri": f"postgresql://repo_search_owner:x@{cfg['host']}/repo_search?sslmode=require"},
            {"uri": "postgresql://repo_search_loader:x@ep-other.neon.tech/repo_search?sslmode=require"},
            {"url": "missing-uri"},
        )
        for body in cases:
            with self.subTest(body=body), self.assertRaises(LoaderFailure):
                resolve_loader_uri("02", "api-fixture",
                                   opener=Mock(return_value=Response(body)), pause=Mock())

    def test_retryable_get_is_bounded_and_auth_failure_is_not_retried(self):
        cfg = shard_config("02")
        uri = f"postgresql://repo_search_loader:x@{cfg['host']}/repo_search?sslmode=require"
        retry = urllib.error.HTTPError("https://fixture.invalid", 503, "busy", {}, None)
        opener = Mock(side_effect=[retry, Response({"uri": uri})])
        pause = Mock()
        self.assertEqual(resolve_loader_uri("02", "api-fixture", opener=opener, pause=pause), uri)
        self.assertEqual(opener.call_count, 2)
        pause.assert_called_once_with(1)

        denied = urllib.error.HTTPError("https://fixture.invalid", 401, "no", {}, None)
        opener = Mock(side_effect=denied)
        with self.assertRaisesRegex(LoaderFailure, "control-plane"):
            resolve_loader_uri("02", "api-fixture", opener=opener, pause=Mock())
        opener.assert_called_once()

    def test_uri_file_is_private_and_contains_no_receipt_output(self):
        cfg = shard_config("02")
        uri = f"postgresql://repo_search_loader:fixture@{cfg['host']}/repo_search?sslmode=require"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "loader-dsn"
            write_loader_uri(path, uri)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(path.read_text(), uri)
            with self.assertRaises(FileExistsError):
                write_loader_uri(path, uri)


if __name__ == "__main__":
    unittest.main()
