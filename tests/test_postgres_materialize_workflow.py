"""Offline guards for the hosted shard dispatch and evidence contract."""
import shutil
import unittest
from pathlib import Path

WORKFLOW = Path(".github/workflows/postgres-materialize.yml")


class HostedMaterializeWorkflowTests(unittest.TestCase):
    def test_plan_pins_main_and_materialize_uses_validated_selection(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        plan, materialize = text.split("\n  materialize:\n", 1)
        self.assertIn("  plan:\n    if: github.ref == 'refs/heads/main'", plan)
        self.assertIn('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"', plan)
        self.assertIn("needs: plan", materialize)
        self.assertIn("fromJSON(needs.plan.outputs.sources)", materialize)
        self.assertIn("if: github.ref == 'refs/heads/main'", materialize)

    def test_one_control_plane_secret_replaces_per_shard_dsns(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("environment: neon-control-plane", text)
        self.assertIn("NEON_API_KEY: " + "$" + "{{ secrets.NEON_API_KEY }}", text)
        self.assertIn("REPO_SEARCH_POSTGRES_LOAD_DSN_FILE", text)
        self.assertNotIn("secrets.REPO_SEARCH_POSTGRES_LOAD_DSN", text)
        self.assertNotIn("REPO_SEARCH_POSTGRES_READ_DSN_02", text)
        self.assertIn("needs.plan.outputs.shard", text)

    def test_remote_shard_publish_uses_same_control_plane_secret(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("publish_gateway:", text)
        self.assertIn("needs: [plan, materialize]", text)
        self.assertIn("needs.plan.outputs.shard != '01'", text)
        self.assertIn("NEON_ROLE: repo_search_owner", text)
        self.assertIn("NEON_ROLE: repo_search_reader", text)
        self.assertIn("REPO_SEARCH_GATEWAY_LOAD_DSN_FILE", text)
        self.assertIn("REPO_SEARCH_REMOTE_READ_DSN_FILE", text)
        self.assertIn("fdw_gateway.py", text)
        self.assertIn('.role=="repo_search_loader" and .database=="repo_search"', text)
        self.assertIn('.shard_id=="01" and .role=="repo_search_owner"', text)

    def test_quota_veto_precedes_loader_and_gateway_resolution(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        load, publish = text.split("\n  publish_gateway:\n", 1)
        for job, target in ((load,"id: resolve"),(publish,"id: gateway_uri")):
            self.assertIn("--transfer-veto",job)
            self.assertLess(job.index("--transfer-veto"), job.index(target))
            self.assertIn('.status=="NO_VETO"',job)
            self.assertIn("pg-transfer-veto",job)
        self.assertIn("RS_TRANSFER_INCLUDE_GATEWAY: '0'",load)
        self.assertIn("RS_TRANSFER_INCLUDE_GATEWAY: '1'",publish)
        self.assertIn("transfer_veto:$veto",load)
        self.assertIn("VETO_OUTCOME:",load)
        self.assertIn('test "$VETO_OUTCOME" = failure && test "$SQL_OUTCOME" = skipped',load)
        self.assertIn("SQL not invoked: transfer guard did not pass",load)
        for job in (load,publish):
            self.assertIn("id: transfer_veto\n        timeout-minutes: 2",job)
        monitor = Path(".github/workflows/postgres-capacity.yml").read_text()
        self.assertIn("schedule:",monitor)
        self.assertIn(".network_status",monitor)
        self.assertIn("FULL",monitor)

    def test_transfer_finalizer_preserves_incomplete_outcome_before_credentials(self):
        load, publish = WORKFLOW.read_text().split("\n  publish_gateway:\n", 1)
        for job, kind, resolve in ((load,"loader","id: resolve"),(publish,"gateway","id: gateway_uri")):
            with self.subTest(kind=kind):
                section = job.split("- name: Preserve transfer check terminal evidence",1)[1]
                step = section.split("- name: Resolve ephemeral",1)[0]
                self.assertIn("if: always()",step)
                self.assertIn("--finalize-transfer-veto",step)
                self.assertIn("VETO_OUTCOME: ",step)
                self.assertNotIn("NEON_API_KEY",step)
                self.assertIn('.provider_status=="NO_VETO" and .check_outcome=="success"',step)
                self.assertLess(job.index("--finalize-transfer-veto"),job.index(resolve))
                self.assertIn(f"pg-transfer-check-outcome-{kind}.json",job.split("path: |")[-1])

    def test_capacity_health_and_pressure_independent(self):
        monitor = Path(".github/workflows/postgres-capacity.yml").read_text()
        self.assertIn('cron: "17 */4 * * *"',monitor)
        health = '.status == "OBSERVED" and .network_status == "OBSERVED"'
        pressure = 'all(.shards[]; .network.status != "FULL" and .network.status != "CRITICAL")'
        self.assertIn("jq -e '"+health+"'",monitor)
        self.assertIn("jq -e '"+pressure+"'",monitor)
        pressure_step = monitor.split("- name: Report critical transfer pressure separately",1)[1].split("- uses:",1)[0]
        self.assertIn("if: always()",pressure_step)
        for status in ("WARNING","CRITICAL","FULL"):
            self.assertIn(f'.network.status == "{status}"',monitor)
        self.assertIn('test -s "$RUNNER_TEMP/pg-capacity-receipt.json"',pressure_step)
        self.assertIn("::error::Transfer pressure UNKNOWN: observation receipt missing",pressure_step)
        self.assertIn("exit 1",pressure_step)

    @unittest.skipUnless(shutil.which("jq"), "jq required for executable predicate controls")
    def test_capacity_predicates_on_receipts(self):
        import json
        import subprocess
        health = '.status == "OBSERVED" and .network_status == "OBSERVED"'
        pressure = 'all(.shards[]; .network.status != "FULL" and .network.status != "CRITICAL")'
        for state, network, severity, h_ok, p_ok in (
                ("DEGRADED","OBSERVED","FULL",False,False),
                ("OBSERVED","DEGRADED","CRITICAL",False,False),
                ("OBSERVED","OBSERVED","WARNING",True,True),
                ("OBSERVED","OBSERVED","OK",True,True)):
            receipt = json.dumps({"status":state,"network_status":network,
                                  "shards":[{"network":{"status":severity}}]})
            with self.subTest(state=state,network=network,severity=severity):
                for predicate, expected in ((health,h_ok),(pressure,p_ok)):
                    run = subprocess.run(["jq","-e",predicate],input=receipt,text=True,capture_output=True,check=False)
                    self.assertEqual(run.returncode,0 if expected else 1)

    def test_batch_is_serial_and_preserves_independent_outcomes(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("max-parallel: 1", text)
        self.assertIn("fail-fast: false", text)
        self.assertIn("source_id:$source", text)
        expression = "$" + "{{ matrix.source }}"
        self.assertIn("SOURCE_ID: " + expression, text)
        self.assertIn(
            "name: postgres-live-generation-receipt-"
            + "$" + "{{ github.run_id }}-"
            + "$" + "{{ github.run_attempt }}-" + expression,
            text,
        )


if __name__ == "__main__":
    unittest.main()
