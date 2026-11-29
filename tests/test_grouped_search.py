import unittest
from dataclasses import replace

from tests.test_multicorpus import _search_hit
from theseus_repo_search.multicorpus import federate_search


class GroupedSearchTests(unittest.TestCase):
    def test_groups_before_global_limit_and_preserves_origins(self):
        a = _search_hit(declaration_id=None, source_row_id='src:a')
        b = replace(a, source_row_id='src:b', source_revision='def456')
        c = replace(a, source_row_id='src:c', text='different text')
        queries = (('a', lambda: [a,c]), ('b', lambda: [b]))
        result = federate_search(queries, (), catalog_sha256='d'*64, limit=2, grouped=True)
        self.assertEqual([h.hit.text for h in result.hits], ['needle','different text'])
        self.assertEqual([h.source_id for h in result.groups[0]], ['a','b'])
        self.assertEqual(result.candidate_count,3)
        self.assertEqual(result.group_count,2)

    def test_graph_rep_is_bound_but_group_order_and_other_roots_preserved(self):
        a = _search_hit(declaration_id=None, source_row_id='src:a')
        b = replace(a, declaration_id='lean:B', source_row_id='src:b')
        c = replace(a, declaration_id='lean:C', source_row_id='src:c')
        result = federate_search((('a',lambda:[a]),('b',lambda:[b]),('c',lambda:[c])), (), catalog_sha256='d'*64, limit=1, grouped=True, prefer_graph=True)
        self.assertEqual(result.hits[0].hit.declaration_id,'lean:B')
        self.assertEqual([h.hit.declaration_id for h in result.groups[0]],[None,'lean:B','lean:C'])

    def test_exact_and_textless_hits_never_collapsed(self):
        a = _search_hit(declaration_id='lean:A', source_row_id='src:a', match_mode='exact')
        b = replace(a, declaration_id='lean:B')
        c = replace(a, declaration_id=None, match_mode='single_term', text=None)
        d = replace(c, source_row_id='src:d', text='')
        result = federate_search((('a',lambda:[a,c,d]),('b',lambda:[b,c,d])), (), catalog_sha256='d'*64, limit=10, grouped=True)
        self.assertEqual(len(result.hits),6)
        self.assertTrue(all(len(g)==1 for g in result.groups))

    def test_same_name_different_content_separate(self):
        a = _search_hit(declaration_id='lean:A', source_row_id='src:a')
        b = replace(a, text='different proof text', source_revision='other')
        result = federate_search((('a',lambda:[a]),('b',lambda:[b])), (), catalog_sha256='d'*64, limit=2, grouped=True)
        self.assertEqual(len(result.groups),2)
