import tempfile
import unittest
from pathlib import Path

from scripts.replay_intake_coverage import replay_coverage
from tests.test_replay_ten_proofs_multicolor import DEP, TARGET, write_fixture
from theseus_repo_search.projection import build_projection


def build_fixture(root):
    artifact = write_fixture(root, bound=True)
    db = root / "index.sqlite"
    build_projection(artifact, db)
    return artifact, db


class IntakeCoverageReplayTests(unittest.TestCase):
    def plan(self, direction="forward", neighbor=DEP):
        return {
            "purpose": "fixture",
            "producer_kind": "lean-dep-viz",
            "required_modules": ["MulticolorTriangleRamsey"],
            "excluded_raw_modules": {},
            "excluded_raw_declarations": {},
            "lexical_boundary": "fixture",
            "witnesses": [{
                "declaration": TARGET,
                "source_path": "MulticolorTriangleRamsey.lean",
                "direction": direction,
                "neighbor": neighbor,
            }],
        }

    def test_exact_source_and_edge_replayed(self):
        with tempfile.TemporaryDirectory() as d:
            artifact, db = build_fixture(Path(d))
            result = replay_coverage(artifact, db, self.plan())
            self.assertEqual(result["coverage"]["graph_nodes"], 2)
            self.assertEqual(result["witnesses"][0]["neighbor"], DEP)
            self.assertEqual(result["status"], "PASS")

    def test_wrong_direction_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            artifact, db = build_fixture(Path(d))
            with self.assertRaisesRegex(ValueError, "dependency absent"):
                replay_coverage(artifact, db, self.plan(direction="reverse"))

    def test_missing_module_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            artifact, db = build_fixture(Path(d))
            plan = self.plan()
            plan["required_modules"].append("Missing")
            with self.assertRaisesRegex(ValueError, "required module"):
                replay_coverage(artifact, db, plan)

    def test_mismatched_index_identity_is_rejected(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as d:
            artifact, db = build_fixture(Path(d))
            with sqlite3.connect(db) as conn:
                conn.execute("UPDATE meta SET value=? WHERE key='artifact_identity'", ("0" * 64,))
            with self.assertRaisesRegex(ValueError, "projection identity"):
                replay_coverage(artifact, db, self.plan())

    def test_cli_reads_plan_from_stdin_and_emits_receipt(self):
        import io
        import json
        from contextlib import redirect_stdout
        from unittest.mock import patch

        from scripts.replay_intake_coverage import main

        with tempfile.TemporaryDirectory() as d:
            artifact, db = build_fixture(Path(d))
            output = io.StringIO()
            args = ["replay", "--artifact", str(artifact), "--db", str(db)]
            with (
                patch("sys.argv", args),
                patch("sys.stdin", io.StringIO(json.dumps(self.plan()))),
                redirect_stdout(output),
            ):
                self.assertEqual(main(), 0)
            self.assertEqual(json.loads(output.getvalue())["status"], "PASS")

    def test_missing_database_does_not_create_it(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            artifact = write_fixture(root, bound=True)
            db = root / "missing.sqlite"
            with self.assertRaisesRegex(ValueError, "database is missing"):
                replay_coverage(artifact, db, self.plan())
            self.assertFalse(db.exists())

    def test_reverse_witness_replayed(self):
        with tempfile.TemporaryDirectory() as d:
            artifact, db = build_fixture(Path(d))
            plan = self.plan(direction="reverse", neighbor=TARGET)
            plan["witnesses"][0]["declaration"] = DEP
            result = replay_coverage(artifact, db, plan)
            self.assertEqual(result["witnesses"][0]["edge_count"], 1)
