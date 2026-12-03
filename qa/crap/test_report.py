import unittest

from report import read_lcov, score


class ReportTests(unittest.TestCase):
    def test_scope_includes_live_serving_but_not_tests_or_unrelated_research(self):
        from report import source_scope

        paths = ["src/pkg/runtime.py", "scripts/producer.py", "gateway/server.py",
                 "research/stateless-serving/preview_app.py",
                 "research/portable-journal/postgres_journal.py",
                 "gateway/test_mcp.py", "research/portable-journal/test_journal.py",
                 "research/other/prototype.py", "archive/old.py"]
        self.assertEqual(source_scope(paths), sorted(paths[:5]))

    def test_formula_and_unknown(self):
        for hits, expected in [((0, 0), 6), ((1, 0), 2.5), ((1, 1), 2)]:
            with self.subTest(hits=hits):
                cov = {"branch": {(2, "0", str(i)): h for i, h in enumerate(hits)}, "line": {}}
                self.assertEqual(score(2, 1, 4, cov), (sum(hits), 2, "branch", expected))
        self.assertEqual(score(2, 1, 4, None), (0, 0, "unknown", None))
        self.assertEqual(score(2, 1, 4, {"branch": {}, "line": {}}), (0, 0, "unknown", None))

    def test_line_fallback_only_within_function(self):
        cov = {"branch": {(7, "0", "0"): 1}, "line": {2: 1, 3: 0, 8: 1}}
        self.assertEqual(score(2, 1, 4, cov), (1, 2, "line", 2.5))

    def test_exact_paths_and_duplicates(self):
        result = read_lcov("SF:src/a.py\nDA:1,0\nBRDA:2,0,0,-\nBRDA:2,0,1,1\nend_of_record\n")
        self.assertEqual(result["src/a.py"]["branch"], {(2, "0", "0"): 0, (2, "0", "1"): 1})
        for bad in ("SF:/a.py\n", "SF:../a.py\n", "DA:1,0\n", "SF:a.py\nDA:1,0\nDA:1,1\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                read_lcov(bad)

    def test_real_complexity_parser(self):
        from crapper.languages import functions_in_file
        source = "def f(x):\n    if x:\n        return 1\n    return 0\n"
        f = functions_in_file("python", source, "fixture.py", ".")[0]
        self.assertEqual(f.complexity, 2)
        self.assertEqual((f.start_line, f.end_line), (1, 4))
