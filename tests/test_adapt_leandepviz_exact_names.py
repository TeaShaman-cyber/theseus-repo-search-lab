"""Exact-name export must not synthesize namespaces for top-level constants."""
import hashlib
import unittest

from scripts.adapt_leandepviz_exact_names import adapt_source

LEGACY = b"""private def graphToJson (g : Graph) : String :=
  let nodes := g.nodes.map fun n =>
    -- If name doesn't contain module prefix, prepend it
    let rawName := ppName n.name
    let fullName :=
      if rawName.contains '.' then
        rawName -- Already has namespace/module prefix
      else
        -- Top-level declaration - prepend module name
        if n.moduleName != "_unknown_" && !n.moduleName.isEmpty then
          s!"{n.moduleName}.{rawName}"
        else
          rawName
    { name := nodeShortName n.name
      fullName := fullName
      module := n.moduleName }
  let edges := g.edges.map fun e =>
    { source := ppName e.source
      target := ppName e.target
      kind := e.kind }
let part := part.trim
let names := roots.splitOn "," |>.map String.trim |>.filter
let prefixes := pref.splitOn "," |>.map String.trim |>.filter
"""


class ExactNameAdapterTests(unittest.TestCase):
    def test_nodes_and_edges_export_the_same_name_representation(self):
        actual = adapt_source(LEGACY, expected_sha256=hashlib.sha256(LEGACY).hexdigest())
        self.assertIn(b"fullName := ppName n.name", actual)
        self.assertIn(b"source := ppName e.source", actual)
        self.assertIn(b"target := ppName e.target", actual)
        self.assertNotIn(b"n.moduleName}.{rawName}", actual)
        self.assertIn(b"module := n.moduleName", actual)

    def test_rejects_changed_export_shape_even_with_matching_hash(self):
        changed = LEGACY.replace(b"rawName.contains", b"rawName.startsWith")
        with self.assertRaises(ValueError):
            adapt_source(changed, expected_sha256=hashlib.sha256(changed).hexdigest())

    def test_rejects_wrong_upstream_hash(self):
        with self.assertRaises(ValueError):
            adapt_source(LEGACY, expected_sha256="0" * 64)

    def test_rejects_changed_edge_representation(self):
        changed = LEGACY.replace(b"source := ppName e.source", b"source := other e.source")
        with self.assertRaisesRegex(ValueError, "unexpected edge identity"):
            adapt_source(changed, expected_sha256=hashlib.sha256(changed).hexdigest())
