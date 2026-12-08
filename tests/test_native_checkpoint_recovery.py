import hashlib
import io
import json
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from scripts.native_checkpoint_recovery import (
    main,
    read_recovery,
    validate_recovery_pins,
    verify_checkpoint,
)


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
            self.assertEqual(read_recovery(json.loads(path.read_text()), root)["source_id"], "lentil")
            for key, value in (("run_id", True), ("archive_sha256", "bad"), ("producer_head", "a" * 64)):
                with self.subTest(key=key):
                    path.write_text(json.dumps({**data, key: value}))
                    with self.assertRaises(ValueError):
                        read_recovery(json.loads(path.read_text()), root)
            path.write_text(json.dumps(data))
            plan_path = root / data["plan"]
            plan = json.loads(plan_path.read_text())
            plan["groups"] = [["Lentil.MetaTheory.Safety"]]
            plan_path.write_text(json.dumps(plan))
            with self.assertRaisesRegex(ValueError, "partial checkpoint"):
                read_recovery(json.loads(path.read_text()), root)

    def test_stream_cli_uses_only_fixed_checkpoint_paths(self):
        import io
        from contextlib import redirect_stdout

        from scripts.native_checkpoint_recovery import main

        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            shutil.copytree(repo / "producer", root / "producer")
            recovery = root / "_recovery"
            recovery.mkdir()
            _, pins = self.fixture(recovery)
            data = json.loads((root / "producer/pilots/lentil-recovery.json").read_text())
            data.update(pins)
            payload = json.dumps(data)
            output = io.StringIO()
            with (
                patch("pathlib.Path.cwd", return_value=root),
                patch("sys.argv", ["recovery"]),
                patch("sys.stdin", io.StringIO(payload)),
                redirect_stdout(output),
            ):
                self.assertEqual(main(), 0)
            self.assertEqual(json.loads(output.getvalue())["source_id"], "lentil")
            with (
                patch("pathlib.Path.cwd", return_value=root),
                patch("sys.argv", ["recovery", "--extract"]),
                patch("sys.stdin", io.StringIO(payload)),
            ):
                self.assertEqual(main(), 0)
            self.assertEqual((recovery / "raw/raw-depgraph.json").read_bytes(), b'{"nodes":[]}')

    def test_invalid_descriptor_schema_and_plan_type(self):
        repo = Path(__file__).resolve().parents[1]
        data = json.loads((repo / "producer/pilots/lentil-recovery.json").read_text())
        for invalid in ([], {**data, "schema": "unknown"}, {**data, "unexpected": True}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "schema"):
                validate_recovery_pins(invalid)
        with self.assertRaisesRegex(TypeError, "plan path"):
            validate_recovery_pins({**data, "plan": 1})

    def test_archive_and_uncompressed_member_size_bounds(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, pins = self.fixture(root)
            with (
                patch("scripts.native_checkpoint_recovery.MAX_BYTES", 1),
                self.assertRaisesRegex(ValueError, "archive size"),
            ):
                verify_checkpoint(archive, pins, root / "out")
            raw = b" " * 2048
            receipt = b"{}"
            with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
                z.writestr("raw-depgraph.json", raw)
                z.writestr("raw-depgraph-receipt.json", receipt)
            pins = {k: hashlib.sha256(v).hexdigest() for k, v in (
                ("archive_sha256", archive.read_bytes()), ("raw_sha256", raw),
                ("receipt_sha256", receipt))}
            with (
                patch("scripts.native_checkpoint_recovery.MAX_RAW_BYTES", 1024),
                self.assertRaisesRegex(ValueError, "member size"),
            ):
                verify_checkpoint(archive, pins, root / "out")
            self.assertFalse((root / "out").exists())

    def test_large_raw_graph_uses_its_own_bound(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive = root / "checkpoint.zip"
            raw, receipt = b" " * 2048, b"{}"
            with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
                z.writestr("raw-depgraph.json", raw)
                z.writestr("raw-depgraph-receipt.json", receipt)
            pins = {k: hashlib.sha256(v).hexdigest() for k, v in (
                ("archive_sha256", archive.read_bytes()), ("raw_sha256", raw),
                ("receipt_sha256", receipt))}
            # Scaled witness of compressed archive < old bound < raw graph.
            with patch("scripts.native_checkpoint_recovery.MAX_BYTES", 1024):
                verify_checkpoint(archive, pins, root / "out")
            self.assertEqual((root / "out/raw-depgraph.json").read_bytes(), raw)
            self.assertEqual((root / "out/raw-depgraph-receipt.json").read_bytes(), receipt)

    def test_receipt_retains_old_bound(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive = root / "checkpoint.zip"
            raw, receipt = b"{}", b" " * 2048
            with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
                z.writestr("raw-depgraph.json", raw)
                z.writestr("raw-depgraph-receipt.json", receipt)
            pins = {k: hashlib.sha256(v).hexdigest() for k, v in (
                ("archive_sha256", archive.read_bytes()), ("raw_sha256", raw),
                ("receipt_sha256", receipt))}
            with (
                patch("scripts.native_checkpoint_recovery.MAX_BYTES", 1024),
                self.assertRaisesRegex(ValueError, "member size"),
            ):
                verify_checkpoint(archive, pins, root / "out")
            self.assertFalse((root / "out").exists())

    def test_recovery_does_not_replace_existing_output(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, pins = self.fixture(root)
            out = root / "out"
            out.mkdir()
            (out / "existing").write_text("preserved")
            with self.assertRaises(FileExistsError):
                verify_checkpoint(archive, pins, out)
            self.assertEqual(list(out.iterdir()), [out / "existing"])
            self.assertEqual((out / "existing").read_text(), "preserved")

    def test_concurrent_empty_destination_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, pins = self.fixture(root)
            out = root / "out"
            original_exists = Path.exists
            calls = 0
            inode = None

            def exists(path):
                nonlocal calls, inode
                result = original_exists(path)
                if path == out:
                    calls += 1
                    if calls == 2:
                        # Another writer creates the empty directory after the
                        # final existence observation but before publication.
                        out.mkdir()
                        inode = out.stat().st_ino
                return result

            with patch.object(Path, "exists", exists), self.assertRaises(FileExistsError):
                verify_checkpoint(archive, pins, out)
            self.assertIsNotNone(inode)
            self.assertEqual(out.stat().st_ino, inode)
            self.assertEqual(list(out.iterdir()), [])
            self.assertEqual(list(root.glob(".checkpoint-*")), [])

    def test_unavailable_atomic_publication_fails_closed(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, pins = self.fixture(root)
            out = root / "out"
            with (
                patch("scripts.native_checkpoint_recovery.ctypes.CDLL", return_value=object()),
                self.assertRaisesRegex(OSError, "atomic no-replace"),
            ):
                verify_checkpoint(archive, pins, out)
            self.assertFalse(out.exists())
            self.assertEqual(list(root.glob(".checkpoint-*")), [])

    def test_forged_member_size_rejected_without_publication(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive = root / "checkpoint.zip"
            raw, receipt = b"x" * 2048, b"{}"
            with ZipFile(archive, "w", compression=ZIP_DEFLATED) as z:
                z.writestr("raw-depgraph.json", raw)
                z.writestr("raw-depgraph-receipt.json", receipt)
            # Forge the raw member's declared uncompressed length in both
            # headers. Keep the actual compressed bytes and original CRC.
            with ZipFile(archive) as z:
                self.assertEqual(z.infolist()[0].filename, "raw-depgraph.json")
                central = z.start_dir
                local = z.infolist()[0].header_offset
            data = bytearray(archive.read_bytes())
            struct.pack_into("<I", data, local + 22, 16)
            struct.pack_into("<I", data, central + 24, 16)
            archive.write_bytes(data)
            pins = {k: hashlib.sha256(v).hexdigest() for k, v in (
                ("archive_sha256", data), ("raw_sha256", raw),
                ("receipt_sha256", receipt))}
            # The standard ZIP reader checks CRC before returning a forged
            # truncated member. The archive digest alone is insufficient.
            with (
                patch("scripts.native_checkpoint_recovery.MAX_RAW_BYTES", 1024),
                self.assertRaises((BadZipFile, ValueError)),
            ):
                verify_checkpoint(archive, pins, root / "out")
            self.assertFalse((root / "out").exists())
            self.assertEqual(list(root.glob(".checkpoint-*")), [])

    def test_stream_length_is_checked_independently_of_zip_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive, pins = self.fixture(root)
            original_open = ZipFile.open
            for payload, reason in ((b"x" * 64, "member size"), (b"", "digest mismatch")):
                with self.subTest(reason=reason):
                    # ZipExtFile normally caps returned bytes at its advertised
                    # length. Inject inconsistent stream output at that boundary
                    # to exercise the verifier's own defense-in-depth checks.
                    def inconsistent_stream(z, entry, *args, payload=payload, **kwargs):
                        if entry.filename == "raw-depgraph.json":
                            return io.BytesIO(payload)
                        return original_open(z, entry, *args, **kwargs)

                    with (
                        patch.object(ZipFile, "open", inconsistent_stream),
                        patch("scripts.native_checkpoint_recovery.MAX_RAW_BYTES", 32),
                        self.assertRaisesRegex(ValueError, reason),
                    ):
                        verify_checkpoint(archive, {**pins, "raw_sha256": hashlib.sha256(payload).hexdigest()}, root / "out")
                    self.assertFalse((root / "out").exists())
                    self.assertEqual(list(root.glob(".checkpoint-*")), [])

    def test_candidate_pins_cannot_be_used_as_acceptance_pins(self):
        repo = Path(__file__).resolve().parents[1]
        pins = json.loads((repo / "producer/pilots/lentil-recovery.json").read_text())
        candidate = {k: v for k, v in pins.items() if k != "artifact_identity"}
        candidate["schema"] = "theseus.native-checkpoint-candidate.v1"
        with self.assertRaisesRegex(ValueError, "schema"):
            validate_recovery_pins(candidate)
        resolved = read_recovery(candidate, repo, candidate=True)
        self.assertEqual(resolved["source_id"], "lentil")
        self.assertNotIn("artifact_identity", resolved)
        for invalid in (pins, {**candidate, "artifact_identity": "a" * 64}, {**candidate, "raw_sha256": "bad"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                read_recovery(invalid, repo, candidate=True)

    def test_cli_candidate_mode_is_explicit_and_defaults_to_acceptance(self):
        for candidate in (False, True):
            with self.subTest(candidate=candidate):
                argv = ["native_checkpoint_recovery"] + (["--candidate"] if candidate else [])
                with (
                    patch.object(sys, "argv", argv),
                    patch.object(sys, "stdin", io.StringIO("{}")),
                    patch.object(sys, "stdout", io.StringIO()),
                    patch("scripts.native_checkpoint_recovery.read_recovery", return_value={}) as read,
                ):
                    self.assertEqual(main(), 0)
                read.assert_called_once_with({}, Path.cwd(), candidate=candidate)
