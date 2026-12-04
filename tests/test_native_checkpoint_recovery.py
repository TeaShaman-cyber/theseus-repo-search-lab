import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from scripts.native_checkpoint_recovery import read_recovery, verify_checkpoint


class CheckpointRecoveryTests(unittest.TestCase):
    def fixture(self, root, extra=False):
        archive = root / "checkpoint.zip"
        raw, receipt = b'{"nodes":[]}', b'{"schema":"fixture"}'
        with ZipFile(archive, "w") as z:
            z.writestr("raw-depgraph.json", raw)
            z.writestr("raw-depgraph-receipt.json", receipt)
            if extra:
                z.writestr("unexpected.json", "{}")
        return archive, {
            "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            "raw_sha256": hashlib.sha256(raw).hexdigest(),
            "receipt_sha256": hashlib.sha256(receipt).hexdigest(),
        }

    def test_exact_checkpoint_members_recovered(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, pins = self.fixture(root)
            out = root / "out"
            verify_checkpoint(archive, pins, out)
            self.assertEqual((out / "raw-depgraph.json").read_bytes(), b'{"nodes":[]}')

    def test_mismatched_hash_is_rejected_before_output(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, pins = self.fixture(root)
            for field in pins:
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "digest"):
                    verify_checkpoint(archive, {**pins, field: "0" * 64}, root / "out")
            self.assertFalse((root / "out").exists())

    def test_unexpected_member_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, pins = self.fixture(root, extra=True)
            with self.assertRaisesRegex(ValueError, "inventory"):
                verify_checkpoint(archive, pins, root / "out")
            self.assertFalse((root / "out").exists())

    def test_versioned_pins_require_complete_plan(self):
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            shutil.copytree(repo / "producer", root / "producer")
            path = root / "producer/pilots/lentil-recovery.json"
            data = json.loads(path.read_text())
            self.assertEqual(read_recovery(path, root)["source_id"], "lentil")
            for key, value in (("run_id", True), ("archive_sha256", "bad"), ("producer_head", "a" * 64)):
                with self.subTest(key=key):
                    path.write_text(json.dumps({**data, key: value}))
                    with self.assertRaises(ValueError):
                        read_recovery(path, root)
            path.write_text(json.dumps(data))
            plan_path = root / data["plan"]
            plan = json.loads(plan_path.read_text())
            plan["groups"] = [["Lentil.MetaTheory.Safety"]]
            plan_path.write_text(json.dumps(plan))
            with self.assertRaisesRegex(ValueError, "partial checkpoint"):
                read_recovery(path, root)
