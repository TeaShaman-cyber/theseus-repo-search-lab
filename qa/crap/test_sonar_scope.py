import unittest

from sonar_scope import coverage_exclusions


class SonarScopeTests(unittest.TestCase):
    def test_exact_scope_preserves_static_analysis_outside_measured_python(self):
        self.assertEqual(
            coverage_exclusions(["src/a.py", "scripts/b.py", "tests/test_a.py", "README.md"],
                                ["src/a.py", "scripts/b.py"], ["src/a.py", "scripts/b.py"]),
            "README.md,tests/test_a.py",
        )

    def test_missing_or_extra_xml_file_fails_closed(self):
        for xml in ([], ["src/a.py", "src/b.py"], ["src/a.py", "src/a.py"]):
            with self.subTest(xml=xml), self.assertRaises(ValueError):
                coverage_exclusions(["src/a.py", "src/b.py"], ["src/a.py"], xml)

    def test_unknown_or_pattern_paths_fail_closed(self):
        for bad in ("src/a,b.py", "src/a b.py", "src/a*.py", "src/a?.py",
                    "src/a\\b.py", "../a.py", "src/a\n.py", 'src/"a".py'):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                coverage_exclusions(["src/a.py", bad], ["src/a.py"], ["src/a.py"])
        with self.assertRaises(ValueError):
            coverage_exclusions(["src/a.py"], ["src/b.py"], ["src/b.py"])

    def test_export_retains_unexecuted_file_and_colliding_basenames(self):
        import json
        import subprocess
        import sys
        import tempfile
        import xml.etree.ElementTree as ET
        from pathlib import Path

        from sonar_scope import export_cobertura

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            evidence = root / "evidence"
            evidence.mkdir()
            scope = ["src/pkg/mod.py", "scripts/pkg/mod.py", "scripts/pkg/never.py"]
            for name in scope:
                p = root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                (p.parent / "__init__.py").touch()
                p.write_text("def f():\n    return 1\n")
            (root / "runner.py").write_text("from src.pkg.mod import f\nfrom scripts.pkg.mod import f as g\nf()\ng()\n")
            config = evidence / "coverage.ini"
            config.write_text(f"[run]\nbranch = True\nsource = src,scripts\nrelative_files = True\ndata_file = {evidence / '.coverage'}\n")
            subprocess.run([sys.executable, "-m", "coverage", "run", "--rcfile", str(config),
                            "runner.py"], cwd=root, check=True)
            (evidence / "report.json").write_text(json.dumps({"scope": scope}))
            export_cobertura(root, evidence, scope)
            tree = ET.parse(evidence / "python.xml")
            files = {row.attrib["filename"]: row for row in tree.findall(".//class")}
            self.assertEqual(set(files), set(scope))
            self.assertEqual(float(files["scripts/pkg/never.py"].attrib["line-rate"]), 0.0)
