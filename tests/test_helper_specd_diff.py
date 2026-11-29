"""Regression controls for the helper's pre-archive spec replay."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.util.spec_from_file_location("helper_diff_gate", ROOT / "tools/specd/check-diff.py")
assert loader is not None and loader.loader is not None
gate = importlib.util.module_from_spec(loader)
loader.loader.exec_module(gate)


class ReplayContextTests(unittest.TestCase):
    def test_existing_spec_is_replayed_from_base_and_restored(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            spec = root / "specs/helper/corpus-awareness"
            spec.mkdir(parents=True)
            (spec / "spec.md").write_text("head spec")
            (spec / "verify.md").write_text("head verify")
            archive = root / "archive"
            archive.mkdir()
            entries = {
                "specs/helper/corpus-awareness/spec.md": ("100644", "blob", "old spec"),
                "specs/helper/corpus-awareness/verify.md": ("100644", "blob", "old verify"),
            }
            with patch.object(gate, "git", side_effect=lambda *args: args[-1].encode()):
                with gate.spec_replay_context(root, archive, {"default:helper/corpus-awareness"}, entries):
                    self.assertEqual((spec / "spec.md").read_text(), "old spec")
                    self.assertEqual((spec / "verify.md").read_text(), "old verify")
            self.assertEqual((spec / "spec.md").read_text(), "head spec")
            self.assertEqual((spec / "verify.md").read_text(), "head verify")

    def test_merge_base_is_computed_for_divergent_tip(self):
        head = "1" * 40
        tip = "2" * 40
        base = "3" * 40
        with patch.object(gate, "git", return_value=base.encode() + b"\n") as git:
            self.assertEqual(gate.resolve_base(tip, head), base)
        git.assert_called_once_with("merge-base", tip, head)

    def test_preview_must_match_committed_head(self):
        with self.assertRaisesRegex(ValueError, "differs"):
            gate.verify_existing_preview(
                {"warnings": [], "files": [{"filename": "spec.md", "merged": "wrong"}]},
                {"spec.md": "head", "verify.md": "same"},
                {"spec.md": "base", "verify.md": "same"},
            )

    def test_noop_preview_uses_base_for_unmodified_files(self):
        gate.verify_existing_preview(
            {"warnings": [], "files": []},
            {"spec.md": "same", "verify.md": "same"},
            {"spec.md": "same", "verify.md": "same"},
        )
