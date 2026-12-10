"""Read-only provider capacity receipt; no real API key or network."""
import unittest

from neon_capacity import capacity_row, capacity_snapshot
from shard_plan import SHARDS


class NeonCapacityTests(unittest.TestCase):
    def test_exact_provider_identity_and_bytes(self):
        shard = "10"
        cfg = SHARDS[shard]
        project = {"id": cfg["project_id"], "branch_logical_size_limit_bytes": 1073741824}
        branch = {"id": cfg["branch_id"], "project_id": cfg["project_id"],
                  "logical_size": 872341504, "current_state": "ready"}
        row = capacity_row(shard, project, branch)
        self.assertEqual(row["status"], "WARNING")
        self.assertEqual(row["free_bytes"], 201400320)
        self.assertEqual(row["used_basis_points"], 8124)
        self.assertEqual(capacity_row(shard, project, {**branch, "logical_size": 1073741824})["status"], "FULL")
        self.assertEqual(capacity_row(shard, project, {**branch, "logical_size": None})["status"], "UNKNOWN")
        self.assertEqual(capacity_row(shard, project, {**branch, "id": "other"})["status"], "UNKNOWN")

    def test_partial_provider_failure_does_not_discard_healthy_capacity(self):
        def read(shard, resource):
            cfg = SHARDS[shard]
            if shard == "10":
                raise OSError("PRIVATE_ERROR")
            if resource == "project":
                return {"id": cfg["project_id"], "branch_logical_size_limit_bytes": 1073741824}
            return {"id": cfg["branch_id"], "project_id": cfg["project_id"],
                    "logical_size": 300000000, "current_state": "ready"}
        result = capacity_snapshot(read)
        self.assertEqual(result["status"], "DEGRADED")
        self.assertEqual(result["observed_shards"], len(SHARDS)-1)
        self.assertEqual(result["shards"][-1]["status"], "UNKNOWN")
        self.assertNotIn("PRIVATE_ERROR", str(result))

    def test_zero_storage_or_limit_is_not_assumed_free(self):
        cfg = SHARDS["10"]
        project = {"id": cfg["project_id"], "branch_logical_size_limit_bytes": 0}
        branch = {"id": cfg["branch_id"], "project_id": cfg["project_id"], "logical_size": 0}
        self.assertEqual(capacity_row("10", project, branch)["status"], "UNKNOWN")

    def test_metadata_only_get_and_bounded_transient_retry(self):
        import io
        import json
        import urllib.error
        from unittest.mock import Mock

        from neon_capacity import metadata_reader
        cfg = SHARDS["10"]
        payload = {"project": {"id": cfg["project_id"], "branch_logical_size_limit_bytes": 1073741824}}
        opener = Mock(side_effect=[
            urllib.error.HTTPError("https://fixture.invalid", 429, "private", {}, None),
            io.BytesIO(json.dumps(payload).encode()),
        ])
        pause = Mock()
        reader = metadata_reader("fixture-key", opener=opener, pause=pause)
        self.assertEqual(reader("10", "project"), payload["project"])
        self.assertEqual(opener.call_count, 2)
        pause.assert_called_once_with(1)
        request = opener.call_args.args[0]
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.full_url, "https://console.neon.tech/api/v2/projects/" + cfg["project_id"])
        self.assertNotIn("fixture-key", request.full_url)
        opener = Mock(side_effect=urllib.error.HTTPError("https://fixture.invalid", 403, "private", {}, None))
        with self.assertRaises(OSError):
            metadata_reader("fixture-key", opener=opener, pause=Mock())("10", "branch")
        opener.assert_called_once()
