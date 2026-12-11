"""Offline checks for bounded, credential-free reserve preparation."""
import unittest
from pathlib import Path

WORKFLOW = Path(".github/workflows/postgres-reserve-prepare.yml")


class ReservePrepareWorkflowTests(unittest.TestCase):
    def test_prepare_missing_sources_independently(self):
        text = WORKFLOW.read_text()
        self.assertIn("leanprover-community-riemann-readable", text)
        self.assertIn("poincare-proof-endpoints", text)
        self.assertIn("max-parallel: 1", text)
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
