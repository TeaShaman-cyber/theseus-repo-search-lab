"""Offline checks for bounded, credential-free reserve preparation."""
import unittest
from pathlib import Path

WORKFLOW = Path(".github/workflows/postgres-reserve-prepare.yml")


class ReservePrepareWorkflowTests(unittest.TestCase):
    def test_prepare_missing_sources_independently(self):
        text = WORKFLOW.read_text()
        self.assertIn("scripts/reserve_prepare_matrix.py", text)
        self.assertIn("max-parallel: 16", text)
        self.assertIn("needs: plan", text)
        self.assertIn("fromJSON(needs.plan.outputs.sources)", text)
        self.assertIn("fail-fast: false", text)
        self.assertIn("SOURCE_ID:", text)
        self.assertIn('printf \'%s\\n\' "$SOURCE_ID" > source-id.txt', text)
        self.assertIn('item = next(x for x in catalog.corpora if x.source_id == os.environ["SOURCE_ID"])', text)

    def test_no_database_or_cloud_authority(self):
        text = WORKFLOW.read_text()
        self.assertIn("permissions:\n  contents: read", text)
        self.assertIn("persist-credentials: false", text)
        self.assertNotIn("secrets.", text)
        self.assertNotIn("environment:", text)
        self.assertIn("prepare_accepted.py", text)
        self.assertIn("stage_manifest", text)
        self.assertIn("generation_id(manifest)", text)
        self.assertIn("accepted_catalog_sha256(catalog)", text)
        self.assertIn("sha256sum reserve-stage.tar.gz", text)
        self.assertIn("retention-days: 3", text)


    def test_batch_selects_exact_remaining_catalog_and_single_retry(self):
        import json
        import runpy
        plan = runpy.run_path("scripts/reserve_prepare_matrix.py")["select_sources"]
        rows = json.loads(Path("producer/accepted-corpora.json").read_text())["corpora"]
        expected = {r["source_id"] for r in rows} - {
            "openai-euler", "leanprover-community-riemann-readable", "poincare-proof-endpoints"}
        self.assertEqual(len(expected), 54)
        self.assertIn("openai-extended-riemann-hypothesis", expected)
        self.assertEqual(plan(rows, "remaining"), sorted(expected))
        self.assertEqual(plan(rows, "openai-euler"), ["openai-euler"])
        for request in ("", "not-accepted", "../fixture"):
            with self.subTest(request=request), self.assertRaises(ValueError):
                plan(rows, request)
        with self.assertRaises(ValueError):
            plan([*rows, rows[0]], "remaining")
        with self.assertRaises(ValueError):
            plan([{"source_id":"bad","split_projection_sha256":None}], "remaining")


class CandidatePrepareWorkflowTests(unittest.TestCase):
    def test_consumed_registry_is_no_work_not_failed_manual_preparation(self):
        import os
        import subprocess
        import sys
        import tempfile
        import textwrap

        workflow = Path(".github/workflows/postgres-candidate-prepare.yml").read_text()
        block = workflow.split("python3 - <<'PY' >> ", 1)[1].split("\n", 1)[1].split("          PY\n", 1)[0]
        code = textwrap.dedent(block)
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "PYTHONPATH": str(Path("src").resolve()), "REQUESTED_SOURCE": ""}
            pr = subprocess.run([sys.executable, "-c", code], cwd=d,
                                env={**env, "GITHUB_EVENT_NAME": "pull_request"},
                                capture_output=True, text=True, check=True)
            self.assertEqual(pr.stdout.strip(), "sources=[]")
            manual = subprocess.run([sys.executable, "-c", code], cwd=d,
                                    env={**env, "GITHUB_EVENT_NAME": "workflow_dispatch"},
                                    capture_output=True, text=True, check=False)
            self.assertNotEqual(manual.returncode, 0)
            self.assertIn("explicit candidate", manual.stderr)
        self.assertIn("if: needs.plan.outputs.sources != '[]'", workflow)
