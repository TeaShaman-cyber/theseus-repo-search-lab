import importlib.util
import io
import json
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
        skill = (ROOT/"skills/repo-search-usage/SKILL.md").read_bytes()
        a = overlay.build_overlay(manifest, skill, "1.0.1")
        self.assertEqual(a, overlay.build_overlay(manifest, skill, "1.0.1"))
        with zipfile.ZipFile(io.BytesIO(a)) as z:
            self.assertEqual(set(z.namelist()),{".codex-plugin/plugin.json","skills/repo-search-usage/SKILL.md"})
            self.assertEqual(json.loads(z.read(".codex-plugin/plugin.json")),
                             {**manifest,"version":"1.0.1","skills":"./skills"})
            self.assertEqual(z.read("skills/repo-search-usage/SKILL.md"),skill)
        with self.assertRaises(ValueError):
            overlay.build_overlay(manifest,skill,"1.0.0")
        with self.assertRaises(ValueError):
            overlay.build_overlay({**manifest,"apps":"other.json"},skill,"1.0.1")

    def test_frozen_trigger_panel_and_tool_names(self):
        cases = json.loads((ROOT/"routing-cases.json").read_text())
        self.assertEqual(len({case["prompt"] for case in cases}), len(cases))
        self.assertGreaterEqual(sum(case["activate"] for case in cases), 6)
        self.assertGreaterEqual(sum(not case["activate"] for case in cases), 6)
        skill = (ROOT/"skills/repo-search-usage/SKILL.md").read_text()
        self.assertTrue(skill.startswith("---\nname: repo-search-usage\ndescription: "))
        description = json.loads(skill.splitlines()[2].removeprefix("description: "))
        self.assertIsInstance(description, str)
        self.assertIn("mathematical research",description)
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

    def test_consumer_route_and_freshness_contract(self):
        root = ROOT.parents[1]
        launcher = '"$HOME/.local/bin/repo-search"'
        preflight = launcher + " query freshness"
        skill = (ROOT / "skills/repo-search-usage/SKILL.md").read_text()
        self.assertIn("Revision: RS_USAGE_V3", skill)
        for path in ("README.md", "AGENTS.md", "docs/workbench-freshness.md"):
            with self.subTest(path=path):
                document = (root / path).read_text()
                self.assertIn(preflight, document)
                self.assertIn("CURRENT", document)
                self.assertIn("./tools/repo-search", document)
        self.assertIn(preflight, skill)
        self.assertIn("same absolute launcher", skill)
        self.assertIn("STALE", skill)
        self.assertIn("UNKNOWN", skill)
        self.assertIn("Do not silently substitute another checkout", skill)

    def test_current_backends_and_degraded_route_contract(self):
        skill = (ROOT / "skills/repo-search-usage/SKILL.md").read_text()
        for marker in ("PostgreSQL/Neon", "hosted Layerbase DuckDB", "local verified DuckDB",
                       "Turso is a legacy profile", "NO_DECLARATION_ID", "missing_source",
                       "known exhausted quota", "query reach", "without a PostgreSQL lexical query",
                       "do not\nclaim recovered source text"):
            self.assertIn(marker,skill)
        self.assertNotIn("Turso handles lexical/source",skill)
        readme = (ROOT.parents[1] / "README.md").read_text()
        self.assertIn("Current PostgreSQL and graph serving profiles",readme)
        self.assertNotIn("The active query plane uses Turso/libSQL",readme)
        self.assertIn("unconfigured development checkout defaults to",readme)
        self.assertIn("legacy Turso profile",readme)
        self.assertIn("retain the successful evidence\nand omissions",skill)
        self.assertIn("source_id-scoped evidence queries over repeated\nbroad fanout",skill)
        self.assertIn("CONNECTION, TIMEOUT,\nDEADLINE and SHARD_CIRCUIT_OPEN are transport/admission observations, not\nmathematical misses",skill)
        self.assertIn("Hosted graph-search still starts from lexical\nseeds",skill)
        self.assertNotIn("graph-search` performs federated Turso retrieval",readme)
        self.assertIn("PostgreSQL for the installed CLI and hosted MCP",readme)
