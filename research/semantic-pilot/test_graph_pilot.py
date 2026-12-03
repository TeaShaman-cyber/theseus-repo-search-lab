import unittest
from graph_pilot import graph_rank, expand, typed_adjacency

class GraphPilotTest(unittest.TestCase):
    def test_graph_rank_is_degree_normalized(self):
        self.assertEqual(graph_rank([0,1],{0:{2,3,4},1:{4}}),[4,2,3])
    def test_no_neighbors_preserves_baseline(self):
        self.assertEqual(expand([2,1,0],{}),[2,1,0])
    def test_graph_can_surface_new_candidate(self):
        self.assertIn(99,expand([0,1,2],{0:{99}}))
    def test_type_value_and_direction(self):
        edges=[(0,1,"value_dependency","ELABORATED_VALUE_DEPENDENCY"),
               (0,1,"type_dependency","ELABORATED_TYPE_DEPENDENCY"),
               (1,2,"value_dependency","STATIC_REFERENCE")]
        forward,reverse=typed_adjacency(edges)
        self.assertEqual(forward,{0:{1}})
        self.assertEqual(reverse,{1:{0}})
    def test_ignore_unbound_or_self_edges(self):
        edges=[(None,1,"value_dependency","ELABORATED_VALUE_DEPENDENCY"),
               (0,0,"type_dependency","ELABORATED_TYPE_DEPENDENCY")]
        self.assertEqual(typed_adjacency(edges),({},{}))

class RevisionColumnTest(unittest.TestCase):
    def test_supported_revision_schemas(self):
        import sqlite3
        from graph_pilot import revision_column
        for column in ("source_revision","source_commit"):
            with sqlite3.connect(":memory:") as db:
                db.execute("CREATE TABLE sources ("+column+" TEXT)")
                self.assertEqual(revision_column(db),column)
    def test_reject_ambiguous_revision(self):
        import sqlite3
        from graph_pilot import revision_column
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE sources (source_revision TEXT, source_commit TEXT)")
            with self.assertRaises(ValueError):
                revision_column(db)
