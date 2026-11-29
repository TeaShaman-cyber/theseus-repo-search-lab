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
