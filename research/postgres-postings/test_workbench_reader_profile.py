import json
import subprocess
import unittest
from unittest.mock import Mock

from shard_plan import shard_config
from workbench_postgres import reader_options

from theseus_repo_search.errors import RepoSearchError

CONFIG = shard_config("01")
URI = "postgresql://repo_search_reader:fixture@" + CONFIG["host"] + "/repo_search?sslmode=require"
ENV = {"REPO_SEARCH_NEON_CLI_PROFILE": "theseus-monitoring-admin"}


class WorkbenchReaderProfileTests(unittest.TestCase):
    def test_local_socket_profile_never_resolves_neon(self):
        run = Mock()
        options = reader_options({"REPO_SEARCH_POSTGRES_PROFILE": "gce-local"}, run=run)
        self.assertEqual(options, {"host": "/var/run/postgresql", "port": 5432,
                                   "dbname": "repo_search", "user": "repo_search_reader",
                                   "sslmode": "disable"})
        run.assert_not_called()

    def test_local_profile_rejects_mixed_or_ambient_config(self):
        for extra in ({"PGHOST": "other"}, {"PGOPTIONS": "fixture"},
                      {"REPO_SEARCH_POSTGRES_READ_DSN": URI}, ENV):
            with self.subTest(extra=extra), self.assertRaises(RepoSearchError):
                reader_options({"REPO_SEARCH_POSTGRES_PROFILE": "gce-local", **extra})
        with self.assertRaises(RepoSearchError):
            reader_options({"REPO_SEARCH_POSTGRES_PROFILE": "unknown"})

    def test_existing_profile_resolves_only_the_pinned_read_role(self):
        run = Mock(return_value=Mock(stdout=json.dumps({"uri": URI}).encode()))
        options = reader_options(ENV, run=run)
        self.assertEqual(options["host"], CONFIG["host"])
        self.assertEqual(options["user"], "repo_search_reader")
        args = run.call_args.args[0]
        self.assertIn("/projects/" + CONFIG["project_id"] + "/connection_uri", args)
        self.assertIn("branch_id=" + CONFIG["branch_id"], args)
        self.assertIn("role_name=repo_search_reader", args)
        self.assertNotIn("fixture", args)
        self.assertTrue(run.call_args.kwargs["capture_output"])

    def test_wrong_role_host_and_profile_are_denied(self):
        for uri in (URI.replace("repo_search_reader", "repo_search_owner"),
                    URI.replace(CONFIG["host"], "ep-other.neon.tech")):
            with self.subTest(uri=uri), self.assertRaises(RepoSearchError) as raised:
                reader_options({"REPO_SEARCH_POSTGRES_READ_DSN": uri})
            self.assertEqual(raised.exception.code, "BLOCKED_QUERY_PROFILE")
        run = Mock()
        with self.assertRaises(RepoSearchError):
            reader_options({"REPO_SEARCH_NEON_CLI_PROFILE": "unknown"}, run=run)
        run.assert_not_called()

    def test_explicit_dsn_does_not_invoke_control_plane(self):
        run = Mock()
        self.assertEqual(reader_options({**ENV, "REPO_SEARCH_POSTGRES_READ_DSN": URI}, run=run)["user"],
                         "repo_search_reader")
        run.assert_not_called()

    def test_failed_or_malformed_resolution_does_not_leak_provider_payload(self):
        for run in (Mock(side_effect=subprocess.CalledProcessError(1, ["neon"], output=b"PRIVATE")),
                    Mock(return_value=Mock(stdout=b"PRIVATE"))):
            with self.assertRaises(RepoSearchError) as raised:
                reader_options(ENV, run=run)
            self.assertEqual(raised.exception.code, "UNAVAILABLE_POSTGRES_AUTH")
            self.assertNotIn("PRIVATE", str(raised.exception))

    def test_missing_and_invalid_shape_are_fail_closed(self):
        for env, stdout in (({}, b"{}"), (ENV, b'{"uri":42}'), (ENV, b"x"*8193)):
            with self.subTest(env=env, size=len(stdout)), self.assertRaises(RepoSearchError):
                reader_options(env, run=Mock(return_value=Mock(stdout=stdout)))

    def test_builder_receives_exact_validated_read_options(self):
        from unittest.mock import patch

        from workbench_postgres import configured_workbench_postgres
        with patch("workbench_postgres.build_reader") as build:
            self.assertIs(configured_workbench_postgres("catalog", {"REPO_SEARCH_POSTGRES_READ_DSN": URI}),
                          build.return_value)
        self.assertEqual(build.call_args.args[0], "catalog")
        self.assertEqual(build.call_args.args[1]["user"], "repo_search_reader")
