import unittest
from ablation import source_prefix, rank_metrics, file_identity

class AblationTest(unittest.TestCase):
    def test_prefix_retains_docs_and_statement(self):
        src="/-- A lemma. -/\ntheorem foo (h : p) : q := by\n  exact h"
        self.assertEqual(source_prefix(src),"/-- A lemma. -/\ntheorem foo (h : p) : q")
    def test_non_tactic_and_definition_unchanged(self):
        for src in ("def foo := by exact 1","theorem foo : p := h","/- theorem foo := by -/"):
            self.assertEqual(source_prefix(src),src)
    def test_nested_binder_not_stripped(self):
        src="theorem foo (h : p := by trivial) : q := by exact h"
        self.assertEqual(source_prefix(src),src)
    def test_metrics(self):
        self.assertEqual(rank_metrics([1,5,11,None]),{"n":4,"hit_at_1":1,"hit_at_5":2,"hit_at_10":2,"mrr_at_10":0.3})
    def test_git_blob_identity(self):
        self.assertEqual(file_identity(b"hello\n","git"),"ce013625030ba8dba906f756967f9e9ca394464a")
