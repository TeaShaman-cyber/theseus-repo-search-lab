"""Read-only provider capacity receipt; no real API key or network."""
import unittest

from neon_capacity import capacity_row, capacity_snapshot
from shard_plan import SHARDS


class NeonCapacityTests(unittest.TestCase):
    def test_network_period_identity_and_conservative_planning(self):
        from datetime import UTC, datetime, timedelta

        from neon_capacity import network_plan, network_row
        now = datetime(2026,12,10,20,0,tzinfo=UTC)
        project = {"id": SHARDS["10"]["project_id"], "data_transfer_bytes": 4468367409,
                   "consumption_period_start":"2026-12-09T10:42:12Z", "consumption_period_end":"2027-01-01T00:00:00Z"}
        row = network_row("10", project, now)
        self.assertEqual(row["status"], "WARNING")
        self.assertEqual(row["remaining_bytes"],531632591)
        self.assertEqual(network_plan(row, 1, now)["status"],"BLOCKED")
        healthy = network_row("10", {**project,"data_transfer_bytes":3_000_000_000}, now)
        self.assertEqual(network_plan(healthy, 500_000_000, now)["status"],"PLANNING_OK")
        self.assertEqual(network_plan(healthy, 1_000_000_001, now)["status"],"BLOCKED")
        self.assertEqual(network_plan(healthy, 1, now+timedelta(minutes=11))["status"],"UNKNOWN")
        self.assertEqual(network_plan(healthy, 1, now-timedelta(seconds=1))["status"],"UNKNOWN")
        self.assertEqual(network_plan(healthy, -1, now)["status"],"UNKNOWN")
        for bad in ({"id":"other"}, {"data_transfer_bytes":True}, {"data_transfer_bytes":-1},
                    {"consumption_period_end":"2026-12-10T00:00:00Z"}, {"consumption_period_start":"bad"}):
            self.assertEqual(network_row("10", {**project,**bad}, now)["status"],"UNKNOWN")

    def test_branch_failure_does_not_discard_network_observation(self):
        from datetime import UTC, datetime
        now = datetime(2026,12,10,20,0,tzinfo=UTC)
        def read(shard, resource):
            if resource == "branch":
                raise OSError("private")
            return {"id":SHARDS[shard]["project_id"],"data_transfer_bytes":0,
                    "consumption_period_start":"2026-12-09T00:00:00Z", "consumption_period_end":"2027-01-01T00:00:00Z"}
        result = capacity_snapshot(read, shards=("10",), now=now)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertEqual(result["network_status"],"OBSERVED")
        self.assertEqual(result["shards"][0]["network"]["status"],"OK")

    def test_timestamp_overflow_preserves_storage_observation(self):
        from datetime import UTC, datetime

        from neon_capacity import network_plan, network_row
        now = datetime(2026, 12, 10, 20, tzinfo=UTC)
        cfg = SHARDS["10"]
        project = {"id": cfg["project_id"], "branch_logical_size_limit_bytes": 1073741824,
                   "data_transfer_bytes": 10, "consumption_period_start": "0001-01-01T00:00:00+01:00",
                   "consumption_period_end": "2027-01-01T00:00:00Z"}
        branch = {"id": cfg["branch_id"], "project_id": cfg["project_id"], "logical_size": 100}
        result = capacity_snapshot(lambda _, resource: project if resource == "project" else branch,
                                   shards=("10",), now=now)
        self.assertEqual(result["status"], "OBSERVED")
        self.assertEqual(result["network_status"], "DEGRADED")
        row = network_row("10", {**project, "consumption_period_start": "2026-12-09T00:00:00Z"}, now)
        self.assertEqual(network_plan({**row, "period_start": project["consumption_period_start"]}, 1, now)["status"], "UNKNOWN")

    def test_transfer_veto_reserves_search_capacity_and_unknown_blocks(self):
        from datetime import UTC, datetime

        from neon_capacity import transfer_veto
        now = datetime(2026,12,11,10,tzinfo=UTC)
        project = {"id":SHARDS["02"]["project_id"],"data_transfer_bytes":4535086251,
                   "consumption_period_start":"2026-12-09T00:00:00Z",
                   "consumption_period_end":"2027-01-01T00:00:00Z"}
        for used, expected in ((0,"NO_VETO"),(3999999999,"NO_VETO"),(4000000000,"BLOCKED"),
                               (4535086251,"BLOCKED"),(6144444453,"BLOCKED"),(None,"UNKNOWN")):
            with self.subTest(used=used):
                result = transfer_veto(lambda *_, used=used: {**project,"data_transfer_bytes":used},("02",),now=now)
                self.assertEqual(result["status"],expected)
                self.assertEqual(result["admission"],"NOT_AUTHORIZED")
        def unavailable(*_):
            raise OSError("private")
        result = transfer_veto(unavailable,("02",),now=now)
        self.assertEqual(result["status"],"UNKNOWN")
        self.assertNotIn("private",str(result))
        result = transfer_veto(lambda *_: project,("01","02"),now=now)
        self.assertEqual(result["status"],"BLOCKED")
        self.assertEqual(len(result["shards"]),2)
        with self.assertRaises(ValueError):
            transfer_veto(lambda *_: project,("02","02"),now=now)

    def test_transfer_veto_main_binds_fixed_roster_and_arguments(self):
        import contextlib
        import io
        import json
        from unittest.mock import patch

        from neon_capacity import main
        env = {"GITHUB_ACTIONS":"true","RUNNER_ENVIRONMENT":"github-hosted",
               "GITHUB_REF":"refs/heads/main","GITHUB_SHA":"fixture","GITHUB_RUN_ID":"123",
               "NEON_API_KEY":"fixture","RS_SHARD_ID":"02","RS_TRANSFER_INCLUDE_GATEWAY":"1"}
        for shard, include, expected in (("02","1",["01","02"]),("02","0",["02"]),("01","1",["01"])):
            with self.subTest(shard=shard,include=include), patch.dict("os.environ",{**env,"RS_SHARD_ID":shard,"RS_TRANSFER_INCLUDE_GATEWAY":include},clear=True), patch("sys.argv",["neon_capacity.py","--transfer-veto"]), patch("neon_capacity.metadata_reader",return_value=lambda *_: None), contextlib.redirect_stdout(io.StringIO()) as out:
                main()
                receipt = json.loads(out.getvalue())
                self.assertEqual([r["shard_id"] for r in receipt["shards"]],expected)
                self.assertEqual(receipt["status"],"UNKNOWN")
        for overrides,args in (({"RS_SHARD_ID":"99"},["--transfer-veto"]),
                               ({"RS_TRANSFER_INCLUDE_GATEWAY":"true"},["--transfer-veto"]),
                               ({},["--unknown"]),({"GITHUB_REF":"refs/heads/test"},["--transfer-veto"])):
            with self.subTest(overrides=overrides,args=args), patch.dict("os.environ",{**env,**overrides},clear=True), patch("sys.argv",["neon_capacity.py",*args]), patch("neon_capacity.metadata_reader",return_value=lambda *_: None), self.assertRaises(ValueError):
                main()

    def test_transfer_check_outcome_distinguishes_incomplete_from_provider_veto(self):
        import json
        import tempfile
        from pathlib import Path

        from neon_capacity import transfer_check_outcome
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipt.json"
            base = {"schema":"theseus.repo-search-transfer-veto.v1","admission":"NOT_AUTHORIZED",
                    "git_revision":"rev","run_id":"123","shards":[{"shard_id":"02","status":"BLOCKED"}],
                    "status":"BLOCKED"}
            for payload, outcome, expected, provider in (
                    (None,"failure","CHECK_INCOMPLETE",None),
                    (b"","failure","CHECK_INCOMPLETE",None),
                    (b"{","failure","CHECK_INCOMPLETE",None),
                    (b"x"*65537,"failure","CHECK_INCOMPLETE",None),
                    (json.dumps(base).encode(),"failure","OBSERVED","BLOCKED"),
                    (json.dumps({**base,"git_revision":"old"}).encode(),"failure","CHECK_INCOMPLETE",None),
                    (json.dumps({**base,"status":"NO_VETO"}).encode(),"success","CHECK_INCOMPLETE",None),
                    (json.dumps({**base,"status":"NO_VETO","shards":[{"shard_id":"02","status":"NO_VETO"}]}).encode(),
                     "success","OBSERVED","NO_VETO"),
                    (json.dumps(base).encode(),"cancelled","CHECK_INCOMPLETE",None)):
                with self.subTest(outcome=outcome,expected=expected,provider=provider):
                    if payload is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.write_bytes(payload)
                    result = transfer_check_outcome(path,("02",),outcome,"rev","123")
                    self.assertEqual(result["status"],expected)
                    self.assertEqual(result["provider_status"],provider)
                    self.assertEqual(result["check_outcome"],outcome)
                    self.assertEqual(result["admission"],"NOT_AUTHORIZED")
            self.assertEqual(transfer_check_outcome(path,("01","02"),"failure","rev","123")["status"],"CHECK_INCOMPLETE")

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
