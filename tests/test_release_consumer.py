import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.consume_accepted_release import (
    RebuildRequired,
    ReleaseEvidenceInvalid,
    verify_and_extract_release,
)
from scripts.package_accepted_artifact import build_release_package
from tests.test_release_package import (
    DESCRIPTOR,
    _accepted_context,
    _write_replay,
    write_fixture,
)


class ReleaseConsumerTests(unittest.TestCase):
    def _build(self, root: Path, *, source_reference=False):
        artifact = write_fixture(root)
        replay = root / "replay.json"
        _write_replay(replay, artifact)
        repo, descriptor, runner, consumer, _ = _accepted_context(
            root, artifact, replay, descriptor_source=DESCRIPTOR
        )
        archive = root / "accepted.tar.gz"
        receipt = root / "release-receipt.json"
        build_release_package(
            artifact=artifact,
            replay=replay,
            source_descriptor=descriptor,
            runner_config=runner,
            consumer_receipt=consumer,
            repository_root=repo,
            archive=archive,
            receipt=receipt,
            **({"source_reference": True} if source_reference else {}),
        )
        return archive, receipt, descriptor, runner

    def test_verified_release_extracts_canonical_artifact_and_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, receipt, descriptor, runner = self._build(root)
            dest = root / "out"
            result = verify_and_extract_release(
                archive=archive,
                receipt=receipt,
                source_descriptor=descriptor,
                runner_config=runner,
                dest=dest,
            )
            self.assertEqual(result["status"], "PASS")
            self.assertTrue((dest / "artifact" / "manifest.json").is_file())
            self.assertTrue((dest / "consumer-receipt.json").is_file())
            self.assertTrue((dest / "replay.json").is_file())
            self.assertEqual(
                result["artifact_identity"],
                json.loads(receipt.read_text(encoding="utf-8"))["artifact"]["identity"],
            )

    def test_cli_confines_paths_to_working_directory(self):
        script = Path(__file__).resolve().parents[1] / "scripts/consume_accepted_release.py"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            workspace = root / "workspace"
            workspace.mkdir()
            archive, receipt, descriptor, runner = self._build(workspace)
            outside = root / "outside"
            outside.mkdir()
            (workspace / "escape").symlink_to(outside, target_is_directory=True)
            external_archive = outside / "accepted.tar.gz"
            external_archive.write_bytes(archive.read_bytes())
            args = {
                "--archive": archive,
                "--receipt": receipt,
                "--source-descriptor": descriptor,
                "--runner-config": runner,
                "--dest": workspace / "verified",
                "--out": workspace / "receipt-out.json",
            }
            def run(paths):
                return subprocess.run(
                    [sys.executable, "-B", str(script),
                     *(str(part) for pair in paths.items() for part in pair)],
                    cwd=workspace, capture_output=True, text=True,
                    env={**os.environ, "PYTHONPATH": str(script.parents[1] / "src")},
                    check=False,
                )
            for flag, path in (
                ("--archive", external_archive),
                ("--archive", workspace / "escape/accepted.tar.gz"),
                ("--dest", outside / "verified"),
                ("--dest", workspace / "escape/verified"),
                ("--out", outside / "receipt-out.json"),
            ):
                with self.subTest(flag=flag, path=path):
                    result = run({**args, flag: path})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("outside release workspace", result.stderr)
                    self.assertFalse(args["--dest"].exists())
                    self.assertFalse((outside / "verified").exists())
                    self.assertFalse((outside / "receipt-out.json").exists())
            args["--out"].write_bytes(b"existing receipt")
            result = run(args)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("verification receipt already exists", result.stderr)
            self.assertEqual(args["--out"].read_bytes(), b"existing receipt")
            self.assertFalse(args["--dest"].exists())
            args["--out"].unlink()
            result = run(args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"], "PASS")
            self.assertTrue(args["--out"].is_file())

    def test_release_recovery_does_not_read_whole_compressed_archive(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, receipt, descriptor, runner = self._build(root)
            read_bytes = Path.read_bytes

            def forbid_archive_read(path):
                if path == archive:
                    raise AssertionError("whole compressed archive read")
                return read_bytes(path)

            with patch.object(Path, "read_bytes", forbid_archive_read):
                result = verify_and_extract_release(
                    archive=archive, receipt=receipt, source_descriptor=descriptor,
                    runner_config=runner, dest=root / "out",
                )
            self.assertEqual(result["status"], "PASS")
            self.assertEqual((root / "out/artifact/sources.jsonl").read_bytes(),
                             (root / "artifact/sources.jsonl").read_bytes())

    def test_late_artifact_validation_failure_does_not_publish_destination(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, receipt, descriptor, runner = self._build(root)
            dest = root / "out"
            with patch("scripts.consume_accepted_release.load_artifact",
                       side_effect=ValueError("late validation failure")), self.assertRaises(ReleaseEvidenceInvalid):
                verify_and_extract_release(
                    archive=archive, receipt=receipt, source_descriptor=descriptor,
                    runner_config=runner, dest=dest,
                )
            self.assertFalse(dest.exists())

    def test_streamed_archive_rejects_bad_inventory_and_member_size(self):
        for case in ("duplicate", "unexpected", "symlink", "size"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                archive, receipt, descriptor, runner = self._build(root)
                with tarfile.open(archive, "r:gz") as source:
                    rows = [(member, source.extractfile(member).read()) for member in source.getmembers()]
                with tarfile.open(archive, "w:gz") as output:
                    for member, data in rows:
                        if case == "symlink" and member.name == "runner.json":
                            link = tarfile.TarInfo(member.name)
                            link.type = tarfile.SYMTYPE
                            link.linkname = "source-descriptor.json"
                            output.addfile(link)
                        elif case == "size" and member.name == "runner.json":
                            data += b" "
                            member.size = len(data)
                            output.addfile(member, io.BytesIO(data))
                        else:
                            output.addfile(member, io.BytesIO(data))
                    if case == "duplicate":
                        member, data = rows[0]
                        output.addfile(member, io.BytesIO(data))
                    elif case == "unexpected":
                        extra = tarfile.TarInfo("unexpected.json")
                        output.addfile(extra, io.BytesIO(b""))
                meta = json.loads(receipt.read_text())
                meta["package"]["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
                meta["package"]["size_bytes"] = archive.stat().st_size
                receipt.write_text(json.dumps(meta))
                dest = root / "out"
                with self.assertRaises(ReleaseEvidenceInvalid):
                    verify_and_extract_release(
                        archive=archive, receipt=receipt, source_descriptor=descriptor,
                        runner_config=runner, dest=dest,
                    )
                self.assertFalse(dest.exists())
                self.assertFalse(list(root.glob(".release-consume-*")))

    def test_verified_release_can_publish_to_existing_empty_directory(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, receipt, descriptor, runner = self._build(root)
            dest = root / "out"
            dest.mkdir()
            result = verify_and_extract_release(
                archive=archive, receipt=receipt, source_descriptor=descriptor,
                runner_config=runner, dest=dest,
            )
            self.assertEqual(result["status"], "PASS")
            self.assertTrue((dest / "artifact/manifest.json").is_file())
            self.assertFalse(list(root.glob(".release-consume-*")))

    def test_release_carries_declared_statement_class_without_claiming_proof(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            artifact = write_fixture(root)
            replay = root / "replay.json"
            _write_replay(replay, artifact)
            payload = json.loads(replay.read_text(encoding="utf-8"))
            payload["corpus_class"] = "STATEMENT_CORPUS"
            payload["proof_evidence"] = "NOT_PROOF_EVIDENCE"
            replay.write_text(json.dumps(payload), encoding="utf-8")
            repo, descriptor, runner, consumer, _ = _accepted_context(
                root, artifact, replay, descriptor_source=DESCRIPTOR
            )
            archive = root / "accepted.tar.gz"
            receipt = root / "release-receipt.json"
            package = build_release_package(
                artifact=artifact, replay=replay, source_descriptor=descriptor,
                runner_config=runner, consumer_receipt=consumer,
                repository_root=repo, archive=archive, receipt=receipt,
            )
            expected = {
                "declared_corpus_class": "STATEMENT_CORPUS",
                "proof_eligibility": "NOT_PROOF_EVIDENCE",
            }
            self.assertEqual(package["evidence"], expected)
            verified = verify_and_extract_release(
                archive=archive, receipt=receipt, source_descriptor=descriptor,
                runner_config=runner, dest=root / "out",
            )
            self.assertEqual(verified["evidence"], expected)

            forged = json.loads(receipt.read_text(encoding="utf-8"))
            forged["evidence"]["declared_corpus_class"] = "PROOF_CORPUS"
            receipt.write_text(json.dumps(forged), encoding="utf-8")
            with self.assertRaises(ReleaseEvidenceInvalid):
                verify_and_extract_release(
                    archive=archive, receipt=receipt, source_descriptor=descriptor,
                    runner_config=runner, dest=root / "rejected",
                )
            self.assertFalse((root / "rejected").exists())

    def test_legacy_release_without_evidence_metadata_stays_compatible_and_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, receipt, descriptor, runner = self._build(root)
            meta = json.loads(receipt.read_text(encoding="utf-8"))
            meta.pop("evidence", None)
            receipt.write_text(json.dumps(meta), encoding="utf-8")
            verified = verify_and_extract_release(
                archive=archive, receipt=receipt, source_descriptor=descriptor,
                runner_config=runner, dest=root / "out",
            )
            self.assertEqual(verified["evidence"], {
                "declared_corpus_class": None,
                "proof_eligibility": "UNKNOWN_NOT_PROOF_EVIDENCE",
            })

    def test_producer_config_drift_requires_rebuild(self):
        for case in ("descriptor", "runner"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                archive, receipt, descriptor, runner = self._build(root)
                target = descriptor if case == "descriptor" else runner
                target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")

                with self.assertRaises(RebuildRequired) as caught:
                    verify_and_extract_release(
                        archive=archive,
                        receipt=receipt,
                        source_descriptor=descriptor,
                        runner_config=runner,
                        dest=root / "out",
                    )
                self.assertIn("REBUILD_REQUIRED", str(caught.exception))
                self.assertFalse((root / "out").exists())

    def test_invalid_or_missing_release_evidence_fails_closed(self):
        cases = ("missing_package", "package_bytes", "member_hash")
        for case in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as d:
                root = Path(d)
                archive, receipt, descriptor, runner = self._build(root)
                if case == "missing_package":
                    archive.unlink()
                elif case == "package_bytes":
                    data = bytearray(archive.read_bytes())
                    data[-10] ^= 1
                    archive.write_bytes(bytes(data))
                elif case == "member_hash":
                    payload = json.loads(receipt.read_text(encoding="utf-8"))
                    payload["package"]["members"][0]["sha256"] = "0" * 64
                    receipt.write_text(json.dumps(payload), encoding="utf-8")

                with self.assertRaises(ReleaseEvidenceInvalid) as caught:
                    verify_and_extract_release(
                        archive=archive,
                        receipt=receipt,
                        source_descriptor=descriptor,
                        runner_config=runner,
                        dest=root / "out",
                    )
                self.assertIn("RELEASE_EVIDENCE_INVALID", str(caught.exception))
                self.assertFalse((root / "out").exists())

    def test_refuses_nonempty_destination(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, receipt, descriptor, runner = self._build(root)
            dest = root / "out"
            dest.mkdir()
            (dest / "old.txt").write_text("stale", encoding="utf-8")
            with self.assertRaises(ValueError):
                verify_and_extract_release(
                    archive=archive,
                    receipt=receipt,
                    source_descriptor=descriptor,
                    runner_config=runner,
                    dest=dest,
                )

    def test_git_reference_omits_text_and_recovers_identical_artifact(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, receipt, descriptor, runner = self._build(root, source_reference=True)
            original = (root / "artifact" / "sources.jsonl").read_bytes()
            with tarfile.open(archive) as f:
                self.assertNotIn("artifact/sources.jsonl", f.getnames())
            with patch("scripts.consume_accepted_release.rehydrate_git_sources", return_value=original):
                result = verify_and_extract_release(archive=archive, receipt=receipt,
                    source_descriptor=descriptor, runner_config=runner, dest=root/"out")
            self.assertEqual(result["status"], "PASS")
            self.assertEqual((root/"out/artifact/sources.jsonl").read_bytes(), original)
            self.assertEqual(result["artifact_identity"],
                             json.loads(receipt.read_text())["artifact"]["identity"])

    def test_git_reference_rejects_changed_source_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, receipt, descriptor, runner = self._build(root, source_reference=True)
            with patch("scripts.consume_accepted_release.rehydrate_git_sources", return_value=b"changed"), self.assertRaises(ReleaseEvidenceInvalid):
                verify_and_extract_release(archive=archive, receipt=receipt,
                    source_descriptor=descriptor, runner_config=runner, dest=root/"out")
            self.assertFalse((root/"out").exists())


if __name__ == "__main__":
    unittest.main()
