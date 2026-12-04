"""Offline contract of the independent native Lean range comparator."""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts.check_lean_lexical_oracle import main


class LexicalOracleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "Fixture.lean"
        self.log = Path(directory.name) / "native.log"
        self.source.write_text("".join(
            f"def witness{i} : Nat := {i}\n" for i in range(7)))
        self.rows = [f"LEX_ORACLE witness{i} {i+1} {i+1}" for i in range(7)]

    def compare(self, rows):
        self.log.write_text("\n".join(rows))
        output = io.StringIO()
        with patch("sys.argv", ["oracle", str(self.source), str(self.log)]), redirect_stdout(output):
            main()
        return output.getvalue()

    def test_complete_ordered_native_ranges(self):
        self.assertIn("LEAN_NATIVE_LEXICAL_ORACLE_PASS 7", self.compare(self.rows))

    def test_missing_and_duplicate_ranges_rejected(self):
        for rows in (self.rows[:-1], [*self.rows[:-1], self.rows[0]]):
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "missing or duplicate"):
                self.compare(rows)

    def test_wrong_name_and_outside_span_rejected(self):
        for last, reason in (("LEX_ORACLE unknown 7 7", "names differ"),
                             ("LEX_ORACLE witness6 7 8", "span outside")):
            with self.subTest(last=last), self.assertRaisesRegex(ValueError, reason):
                self.compare([*self.rows[:-1], last])
