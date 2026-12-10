"""Gateway publication contract: current discovery sees verified remote generations."""
import unittest

from fdw_gateway import gateway_server_name, validate_remote_options
from hosted_materialize import LoaderFailure
from shard_plan import shard_config


class FdwGatewayUnitTests(unittest.TestCase):
    def test_server_name_is_derived_only_from_versioned_shard_id(self):
        self.assertEqual(gateway_server_name("02"), "repo_search_shard_02")
        for bad in ("2", "002", "02;drop", "shard-02", "01"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                gateway_server_name(bad)

    def test_remote_reader_options_are_fixed_to_selected_shard(self):
        cfg = shard_config("02")
        options = {
            "host": cfg["host"],
            "port": 5432,
            "dbname": "repo_search",
            "user": "repo_search_reader",
            "password": "fixture",
            "sslmode": "verify-full",
            "channel_binding": "require",
        }
        self.assertEqual(validate_remote_options("02", options)["host"], cfg["host"])
        for field, value in (
            ("host", "ep-other.neon.tech"),
            ("dbname", "other"),
            ("user", "repo_search_owner"),
            ("port", 5433),
        ):
            with self.subTest(field=field), self.assertRaises(LoaderFailure):
                validate_remote_options("02", {**options, field: value})


if __name__ == "__main__":
    unittest.main()
