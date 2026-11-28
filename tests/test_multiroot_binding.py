"""Regression reproducer for #248 (before multi-root authority support)."""
import unittest

from theseus_repo_search.model import Node
from theseus_repo_search.sources import _chunks_from_text, bind_node_sources


class MultiRootBindingTests(unittest.TestCase):
    def test_declaration_in_library_srcdir_retains_real_path(self):
        path = "proof/maintheorem/CountedRoute/Main.lean"
        node = Node.from_lean(
            full_name="CountedRoute.mainTheoremHolds",
            name="mainTheoremHolds",
            kind="thm",
            module="CountedRoute.Main",
            source_commit="a" * 40,
        )
        chunks = _chunks_from_text(
            path, "namespace CountedRoute\ntheorem mainTheoremHolds : True := by trivial\n",
            source_revision="a" * 40,
        )
        self.assertEqual(bind_node_sources([node], chunks)[0].source_path, path)
