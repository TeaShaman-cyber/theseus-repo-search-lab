"""Offline pilot reconstruction must preserve logical row order and authority."""
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from scripts.rebuild_poincare_pilot import ARCHIVE_NAME, populate, range_digest, recover


def fixture_archive(path):
    manifest = {"schema": "theseus.repo-index.v1", "source": {"commit": "fixture"},
                "scope": {"root_modules": ["Fixture"], "dependency_boundary": "internal_only"},
                "producer": {"kind": "fixture"}, "created_from_authoritative_commit": True,
                "counts": {"nodes": 1}}
    nodes = [{"id": "n", "name": "point", "kind": "theorem", "module": "Fixture",
              "source_path": "a.lean", "source_start_line": 1, "source_end_line": 1,
              "source_commit": "fixture"}]
    sources = [{"id": f"s{i}", "source_commit": "fixture", "source_path": "a.lean",
                "source_start_line": i, "source_end_line": i, "declaration_hint": None,
                "text": "point", "content_sha256": hashlib.sha256(b"point").hexdigest()}
               for i in range(1, 10)]
    with tarfile.open(path, "w:gz") as archive:
        for name, data in (("manifest.json", json.dumps(manifest)),
                           ("nodes.jsonl", "\n".join(map(json.dumps, nodes))+"\n"),
                           ("sources.jsonl", "\n".join(map(json.dumps, sources))+"\n")):
            payload = data.encode()
            member = tarfile.TarInfo("artifact/"+name)
            member.size = len(payload)
            archive.addfile(member, io.BytesIO(payload))
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PoincarePilotRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / ARCHIVE_NAME
        self.digest = fixture_archive(self.archive)

    def test_populate_preserves_pilot_order_and_metadata(self):
        with closing(sqlite3.connect(":memory:")) as db, self.archive.open("rb") as stream:
            populate(db, stream, 9, "a"*64)
            self.assertEqual(db.execute("SELECT id FROM sources ORDER BY rowid").fetchall(),
                             [(f"s{i}",) for i in (4, 8, 1, 2, 3, 5, 6, 7, 9)])
            self.assertEqual(db.execute("SELECT count(*) FROM nodes").fetchone(), (1,))
            meta = dict(db.execute("SELECT key,value FROM meta"))
            self.assertEqual(meta["artifact_identity"], "a"*64)
            self.assertEqual(meta["projection_profile"], "repo-search-layerbase-lexical-pilot-v1")
            self.assertNotIn("split_projection_sha256", meta)
            self.assertEqual(db.execute("SELECT count(*) FROM sources_fts WHERE sources_fts MATCH 'point'").fetchone(), (9,))
            expected = hashlib.sha256()
            for row in db.execute("SELECT rowid,* FROM sources WHERE rowid BETWEEN 2 AND 4 ORDER BY rowid"):
                expected.update(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()+b"\n")
            self.assertEqual(range_digest(db, 1, 4), expected.hexdigest())

    def test_wrong_count_rejected(self):
        with (closing(sqlite3.connect(":memory:")) as db, self.archive.open("rb") as stream,
              self.assertRaises(ValueError)):
            populate(db, stream, 10, "a"*64)

    def test_fixed_workspace_rejects_symlink_input(self):
        target = self.root / "other.tar.gz"
        self.archive.rename(target)
        self.archive.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "regular input"):
            recover(self.root)
        self.assertFalse((self.root / "pilot.sqlite").exists())

    def test_cli_rejects_caller_supplied_paths(self):
        script = Path(__file__).resolve().parents[1] / "scripts/rebuild_poincare_pilot.py"
        proc = subprocess.run(
            [sys.executable, "-B", str(script), str(self.archive), "elsewhere.sqlite"],
            cwd=self.root, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(script.parents[1] / "src")},
            check=False,
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("unrecognized arguments", proc.stderr)
        self.assertEqual(set(self.root.iterdir()), {self.archive})

    def test_dangling_output_symlink_is_never_replaced(self):
        output = self.root / "pilot.sqlite"
        target = self.root / "not-created"
        output.symlink_to(target)
        with self.assertRaises(FileExistsError):
            recover(self.root)
        self.assertTrue(output.is_symlink())
        self.assertFalse(target.exists())

    def test_wrong_archive_never_creates_output(self):
        output = self.root / "pilot.sqlite"
        with self.assertRaisesRegex(ValueError, "archive digest"):
            recover(self.root)
        self.assertFalse(output.exists())

    def test_existing_output_is_never_replaced(self):
        output = self.root / "pilot.sqlite"
        output.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            recover(self.root)
        self.assertEqual(output.read_bytes(), b"keep")

    def test_failed_validation_cleans_candidate(self):
        with (patch("scripts.rebuild_poincare_pilot.ARCHIVE_SHA256", self.digest),
              patch("scripts.rebuild_poincare_pilot.EXPECTED_ROWS", 9),
              self.assertRaisesRegex(ValueError, "counts")):
            recover(self.root)
        self.assertEqual(set(self.root.iterdir()), {self.archive})

    def test_verified_candidate_is_published_without_mutating_archive(self):
        output = self.root / "pilot.sqlite"
        with closing(sqlite3.connect(":memory:")) as db, self.archive.open("rb") as stream:
            populate(db, stream, 9, "a"*64)
            expected = range_digest(db, 0, 9)
        with (patch("scripts.rebuild_poincare_pilot.ARCHIVE_SHA256", self.digest),
              patch("scripts.rebuild_poincare_pilot.EXPECTED_ROWS", 9),
              patch("scripts.rebuild_poincare_pilot.EXPECTED_CHARS", 45),
              patch("scripts.rebuild_poincare_pilot.EXPECTED_NODES", 1),
              patch("scripts.rebuild_poincare_pilot.RANGES", ((9, expected),))):
            receipt = recover(self.root)
        self.assertEqual(receipt["status"], "LOCAL_PILOT_REPLAY_PASS")
        self.assertEqual(receipt["release_authority"], "NONE")
        self.assertEqual(hashlib.sha256(self.archive.read_bytes()).hexdigest(), self.digest)
        with closing(sqlite3.connect(output.as_uri()+"?mode=ro", uri=True)) as db:
            self.assertEqual(range_digest(db, 0, 9), expected)
        self.assertEqual(set(self.root.iterdir()), {self.archive, output})
