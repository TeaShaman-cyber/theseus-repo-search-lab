"""Verify private function composition without mutating the MCP build."""
import json
import tempfile
import unittest
from pathlib import Path

from heartbeat_output import compose, prepare

SCHEDULE = {"poincare-heartbeat": {"schedule": "*/15 * * * *", "function": "api/heartbeat"}}
TRIGGER = [{"type": "schedule/v1beta"}]


class HeartbeatOutputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.main = self.root / "main"
        self.private = self.root / "private"
        self.func = self.private / "functions/api/heartbeat.func"
        self.func.mkdir(parents=True)
        (self.main / "functions/python.func").mkdir(parents=True)
        self.main_config = {"version": 3, "routes": [{"src": "/(.*)", "dest": "/python"}],
                            "schedules": {}}
        (self.main / "config.json").write_text(json.dumps(self.main_config))
        (self.private / "config.json").write_text(json.dumps({"version": 3, "schedules": SCHEDULE}))
        self.spec = {"runtime": "python3.12", "handler": "vc__handler__python.vc_handler",
                     "experimentalTriggers": TRIGGER}
        (self.func / ".vc-config.json").write_text(json.dumps(self.spec))
        for name in ("api/heartbeat.py", "canary/heartbeat.py", "scripts/__init__.py",
                     "src/theseus_repo_search/turso_group_reader.py", "vc__handler__python.py",
                     "_vendor/vercel_runtime/vc_init.py"):
            path = self.func / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# fixture")
        (self.private / "static").mkdir()
        (self.private / "static/extra.py").write_text("not for publication")

    def test_preserves_routes_and_copies_only_private_function(self):
        compose(self.main, self.private)
        config = json.loads((self.main / "config.json").read_text())
        self.assertEqual(config, dict(self.main_config, schedules=SCHEDULE))
        self.assertTrue((self.main / "functions/api/heartbeat.func/api/heartbeat.py").is_file())
        self.assertFalse((self.main / "static/extra.py").exists())
        self.assertTrue((self.main / "functions/python.func").is_dir())

    def test_rejects_nonprivate_or_nonstandalone_output(self):
        for spec in (dict(self.spec, experimentalTriggers=[]),
                     dict(self.spec, filePathMap={"api/heartbeat.py": "api/heartbeat.py"})):
            with self.subTest(spec=spec):
                (self.func / ".vc-config.json").write_text(json.dumps(spec))
                with self.assertRaises(ValueError):
                    compose(self.main, self.private)
                self.assertEqual(json.loads((self.main / "config.json").read_text()), self.main_config)
                self.assertFalse((self.main / "functions/api/heartbeat.func").exists())

    def test_prepare_does_not_copy_mcp_or_bundle(self):
        stage = self.root / "stage"
        stage.mkdir()
        for name in ("src", "scripts", "canary", "journal", "bundle"):
            (stage / name).mkdir()
        (stage / "canary/heartbeat_entry.py").write_text("# fixture")
        for name in ("requirements.txt", ".python-version", "app.py"):
            (stage / name).write_text("fixture")
        target = self.root / "new-private"
        prepare(stage, target)
        config = json.loads((target / "vercel.json").read_text())
        self.assertIsNone(config["framework"])
        self.assertEqual(config["schedules"], SCHEDULE)
        self.assertEqual(config["functions"]["api/heartbeat.py"]["experimentalTriggers"], TRIGGER)
        self.assertFalse((target / "app.py").exists())
        self.assertFalse((target / "bundle").exists())
        self.assertTrue((target / "api/heartbeat.py").is_file())
