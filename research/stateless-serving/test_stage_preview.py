"""Preserve the locked journal dependency selection without a real build."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stage_preview import journal_driver_requirements, stage_journal


class JournalDriverRequirementsTests(unittest.TestCase):
    def test_exact_pins_and_hash_continuations_are_preserved(self):
        selected = (
            "psycopg==3.2.9 \\\n"
            "    --hash=sha256:fixture\n"
            "psycopg-binary==3.2.9 \\\n"
            "    --hash=sha256:binary\n"
            "certifi==2026.1.1\n"
        )
        exported = "# fixture\ntyping-extensions==4.15.0\n" + selected + "unrelated==1.0\n"
        self.assertEqual(journal_driver_requirements(exported), selected)

    def test_empty_or_unrelated_export_has_no_selected_pins(self):
        self.assertEqual(journal_driver_requirements("# fixture\nother==1.0\n"), "")

    def test_journal_stage_preserves_exact_source_and_lock_bytes(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            requirements = out / "requirements.txt"
            requirements.write_text("existing==1.0\n")
            with patch("stage_preview.subprocess.check_output", return_value="psycopg==3.2.9\n"):
                stage_journal(root, out, "a" * 40)
            self.assertEqual(requirements.read_text(), "existing==1.0\npsycopg==3.2.9\n")
            self.assertEqual((out / "journal/revision.txt").read_text(), "a" * 40 + "\n")
            for name in ("postgres_journal.py", "runtime_journal.py"):
                self.assertEqual((out / "journal" / name).read_bytes(),
                                 (root / "research/portable-journal" / name).read_bytes())
            for name in ("adapter.py", "server.py", "stage_bridge.py", "compact_trace.py", "otlp_export.py"):
                self.assertEqual((out / "journal" / name).read_bytes(), (root / "gateway" / name).read_bytes())

    def test_heartbeat_is_opt_in_and_private(self):
        from stage_preview import preview_config, stage_heartbeat
        self.assertNotIn("schedules", preview_config(False))
        config = preview_config(True)
        self.assertEqual(config["schedules"], {
            "poincare-heartbeat": {"schedule": "*/15 * * * *", "entrypoint": "jobs/heartbeat.py"}
        })
        self.assertEqual(config["functions"]["jobs/heartbeat.py"]["experimentalTriggers"],
                         [{"type": "schedule/v1beta"}])
        self.assertNotIn("path", config["schedules"]["poincare-heartbeat"])
        self.assertNotIn("rewrites", config)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            with self.assertRaisesRegex(ValueError, "journal"):
                stage_heartbeat(out)
            (out / "journal").mkdir()
            (out / "canary").mkdir()
            source = out / "canary/heartbeat_entry.py"
            source.write_text("# verified runtime fixture\n")
            stage_heartbeat(out)
            self.assertEqual((out / "jobs/heartbeat.py").read_bytes(), source.read_bytes())
