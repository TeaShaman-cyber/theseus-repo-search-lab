"""Bundle admission tests without cloud or database dependencies."""
import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from reserve_import_bundle import bundle_stages, extract_stage


def add(tar, name, data):
    member = tarfile.TarInfo(name)
    member.size = len(data)
    tar.addfile(member, io.BytesIO(data))


class BundleTests(unittest.TestCase):
    def test_candidate_delivery_cannot_be_confused_with_accepted_delivery(self):
        from reserve_import_bundle import CANDIDATE_EXTRA, INNER, unpack_stage

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bundle = root / "batch.tar"
            data = b"fixture"
            digest = hashlib.sha256(data).hexdigest()
            with tarfile.open(bundle, "w") as tar:
                add(tar, "inactive-candidate-123-1-alpha/candidate-stage.tar.gz", data)
                add(tar, "inactive-candidate-123-1-alpha/candidate-stage.sha256",
                    f"{digest}  candidate-stage.tar.gz\n".encode())
                add(tar, "inactive-candidate-123-1-alpha/candidate-summary.json", b"{}")
            with tarfile.open(bundle) as tar:
                with self.assertRaises(ValueError):
                    bundle_stages(tar)
                stages = bundle_stages(tar, candidate=True)
                self.assertEqual(list(stages), ["alpha"])
                self.assertEqual(extract_stage(tar, stages["alpha"], root, candidate=True).read_bytes(), data)
            inner = root / "inner.tar.gz"
            with tarfile.open(inner, "w:gz") as tar:
                for name in INNER | CANDIDATE_EXTRA:
                    add(tar, name, b"x")
            out = root / "out"
            out.mkdir()
            with self.assertRaises(ValueError):
                unpack_stage(inner, out)
            unpack_stage(inner, out, candidate=True)
            self.assertTrue((out / "split/edges.csv").is_file())

    def test_exact_inventory_and_hash(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bundle = root / "batch.tar"
            data = b"fixture"
            digest = hashlib.sha256(data).hexdigest()
            with tarfile.open(bundle, "w") as tar:
                add(tar, "./reserve-stage-123-1-alpha/reserve-stage.tar.gz", data)
                add(tar, "./reserve-stage-123-1-alpha/reserve-stage.sha256",
                    f"{digest}  reserve-stage.tar.gz\n".encode())
            with tarfile.open(bundle) as tar:
                stages = bundle_stages(tar)
                self.assertEqual(list(stages), ["alpha"])
                path = extract_stage(tar, stages["alpha"], root)
                self.assertEqual(path.read_bytes(), data)

    def test_reject_duplicate_source_and_unexpected_member(self):
        for names in (
            ["reserve-stage-1-1-alpha/reserve-stage.tar.gz",
             "reserve-stage-2-1-alpha/reserve-stage.tar.gz"],
            ["../outside"],
        ):
            with self.subTest(names=names), tempfile.TemporaryDirectory() as d:
                bundle = Path(d) / "batch.tar"
                with tarfile.open(bundle, "w") as tar:
                    for name in names:
                        add(tar, name, b"x")
                with tarfile.open(bundle) as tar, self.assertRaises(ValueError):
                    bundle_stages(tar)

    def test_reject_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bundle = root / "batch.tar"
            with tarfile.open(bundle, "w") as tar:
                add(tar, "reserve-stage-1-1-alpha/reserve-stage.tar.gz", b"x")
                add(tar, "reserve-stage-1-1-alpha/reserve-stage.sha256",
                    b"0" * 64 + b"  reserve-stage.tar.gz\n")
            with tarfile.open(bundle) as tar, self.assertRaises(ValueError):
                extract_stage(tar, bundle_stages(tar)["alpha"], root)
