import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "plugin-overlays/repo-search-app-backed"
spec = importlib.util.spec_from_file_location("build_repo_search_overlay", ROOT/"build_overlay.py")
overlay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(overlay)


class RepoSearchSkillOverlayTest(unittest.TestCase):
    def test_existing_app_manifest_and_skill_only_overlay(self):
        manifest = {"apps": "./.app.json", "name": "dev-existing-app",
                    "version": "1.0.0", "description": "Existing App",
                    "interface": {"displayName": "Existing App"}}
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)/"manifest.json"
            base.write_text(json.dumps(manifest))
            a, b = Path(d)/"a.zip", Path(d)/"b.zip"
            for p in (a,b):
                overlay.build_overlay(ROOT,base,p,"1.0.1")
            self.assertEqual(a.read_bytes(),b.read_bytes())
            with zipfile.ZipFile(a) as z:
                self.assertEqual(set(z.namelist()),{".codex-plugin/plugin.json","skills/repo-search-usage/SKILL.md"})
                self.assertEqual(json.loads(z.read(".codex-plugin/plugin.json")),
                                 {**manifest,"version":"1.0.1","skills":"./skills"})
                self.assertEqual(z.read("skills/repo-search-usage/SKILL.md"),
                                 (ROOT/"skills/repo-search-usage/SKILL.md").read_bytes())
            with self.assertRaises(ValueError):
                overlay.build_overlay(ROOT,base,b,"1.0.0")
            base.write_text(json.dumps({**manifest,"apps":"other.json"}))
            with self.assertRaises(ValueError):
                overlay.build_overlay(ROOT,base,b,"1.0.1")

    def test_frozen_trigger_panel_and_tool_names(self):
        cases = json.loads((ROOT/"routing-cases.json").read_text())
        self.assertEqual(len({case["prompt"] for case in cases}), len(cases))
        self.assertGreaterEqual(sum(case["activate"] for case in cases), 6)
        self.assertGreaterEqual(sum(not case["activate"] for case in cases), 6)
        skill = (ROOT/"skills/repo-search-usage/SKILL.md").read_text()
        self.assertTrue(skill.startswith("---\nname: repo-search-usage\ndescription: "))
        self.assertIn("REPO_SEARCH_SKILL_PROBE",skill)
        for case in cases:
            if case["activate"]:
                self.assertIn(case["route"],skill)
            else:
                self.assertIsNone(case["route"])
        for name in ("repo_search","repo_graph_search","repo_discover","repo_context",
                     "repo_request_get","repo_review","repo_feedback","repo_feedback_get",
                     "portable_scope","portable_search","portable_context"):
            self.assertIn(name,skill)
