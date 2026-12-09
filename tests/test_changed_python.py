"""L0 file selection follows the established cookbook changed-file route."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.check_changed_python import changed_files, check, main


class ChangedPythonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "QA")
        self.git("config", "user.email", "qa@example.invalid")
        for path in ("old.py", "deleted.py", "staged.py", "renamed.py"):
            (self.root / path).write_text("x = 1\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("branch", "baseline")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args], text=True)

    def test_committed_staged_unstaged_untracked_and_renamed(self):
        (self.root / "committed.py").write_text("x = 2\n")
        self.git("add", "committed.py")
        self.git("commit", "-qm", "change")
        (self.root / "old.py").write_text("x = 3\n")
        (self.root / "staged.py").write_text("x = 4\n")
        self.git("add", "staged.py")
        self.git("mv", "renamed.py", "renamed new.py")
        (self.root / "deleted.py").unlink()
        (self.root / "research").mkdir()
        (self.root / "research" / "new.py").write_text("x = 5\n")
        (self.root / "note.txt").write_text("not Python")
        self.assertEqual(changed_files(self.root, "baseline"),
                         ["committed.py", "old.py", "renamed new.py", "research/new.py", "staged.py"])

    def test_type_change_to_regular_file_selected(self):
        target = self.root / "link.py"
        target.symlink_to("old.py")
        self.git("add", "link.py")
        self.git("commit", "-qm", "link")
        self.git("branch", "link-baseline")
        target.unlink()
        target.write_text("x = 2\n")
        self.assertIn("link.py", changed_files(self.root, "link-baseline"))
        self.git("add", "link.py")
        self.assertIn("link.py", changed_files(self.root, "link-baseline"))
        self.git("commit", "-qm", "regular")
        self.assertIn("link.py", changed_files(self.root, "link-baseline"))
        target.unlink()
        target.symlink_to("old.py")
        self.assertNotIn("link.py", changed_files(self.root, "link-baseline"))

    def test_only_py312_paths_are_checked(self):
        for path in ("gateway/api.py", "research/stateless-serving/a.py",
                     "research/portable-journal/a.py", "research/postgres-postings/a.py"):
            with (
                self.subTest(path=path),
                patch("scripts.check_changed_python.changed_files", return_value=[path]),
                patch("scripts.check_changed_python.shutil.which", return_value="/tool/ruff"),
                patch("scripts.check_changed_python.subprocess.run") as run,
            ):
                run.return_value.returncode = 0
                self.assertEqual(check(self.root, "baseline"), 0)
                run.assert_called_once()
                self.assertIn("py312", run.call_args.args[0])
                self.assertIn(path, run.call_args.args[0])

    def test_no_changes_does_not_invoke_ruff(self):
        with patch("scripts.check_changed_python.shutil.which") as which:
            self.assertEqual(check(self.root, "baseline"), 0)
            which.assert_not_called()

    def test_missing_ruff_not_success(self):
        (self.root / "new.py").write_text("x = 1\n")
        with patch("scripts.check_changed_python.shutil.which", return_value=None):
            self.assertEqual(check(self.root, "baseline"), 2)

    def test_research_file_gets_checked(self):
        (self.root / "research").mkdir()
        (self.root / "research" / "new.py").write_text("import sys\n")
        files = changed_files(self.root, "baseline")
        with (
            patch("scripts.check_changed_python.changed_files", return_value=files),
            patch("scripts.check_changed_python.shutil.which", return_value="/tool/ruff"),
            patch("scripts.check_changed_python.subprocess.run") as run,
        ):
            run.return_value.returncode = 1
            self.assertEqual(check(self.root, "baseline"), 1)
            self.assertIn("research/new.py", run.call_args.args[0])

    def test_explicit_import_rule_and_both_target_profiles(self):
        with (
            patch("scripts.check_changed_python.changed_files", return_value=["research/new.py", "gateway/api.py"]),
            patch("scripts.check_changed_python.shutil.which", return_value="/tool/ruff"),
            patch("scripts.check_changed_python.subprocess.run") as run,
        ):
            run.return_value.returncode = 0
            self.assertEqual(check(self.root, "baseline"), 0)
            self.assertEqual(run.call_count, 2)
            for call, target, path in zip(run.call_args_list, ("py311", "py312"),
                                          ("research/new.py", "gateway/api.py"), strict=True):
                args = call.args[0]
                self.assertIn(target, args)
                self.assertIn("I001", args[args.index("--extend-select")+1].split(","))
                self.assertIn(path, args)

    def test_main_missing_base_and_no_changes(self):
        with patch("scripts.check_changed_python.Path.cwd", return_value=self.root):
            with patch.dict(os.environ, {"THESEUS_DEV_BASE_REF": "baseline"}):
                self.assertEqual(main(), 0)
            with patch.dict(os.environ, {"THESEUS_DEV_BASE_REF": "absent-ref"}):
                self.assertEqual(main(), 2)

    @unittest.skipUnless(shutil.which("ruff"), "actual Ruff required")
    def test_actual_ruff_import_order_rejects_then_accepts(self):
        target = self.root / "imports.py"
        target.write_text("import sys\nimport os\nprint(sys.version, os.name)\n")
        self.assertEqual(check(self.root, "baseline"), 1)
        target.write_text("import os\nimport sys\n\nprint(sys.version, os.name)\n")
        self.assertEqual(check(self.root, "baseline"), 0)


if __name__ == "__main__":
    unittest.main()
