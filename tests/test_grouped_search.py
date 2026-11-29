import unittest
from dataclasses import replace

from tests.test_multicorpus import _search_hit
from theseus_repo_search.cli import _grouped_payload, _search_hit_dict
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

    def test_occurrence_deltas_round_trip_mixed_provenance_and_duplicate_ids(self):
        a = _search_hit(declaration_id='lean:A', source_row_id='src:a')
        b = replace(a, source_row_id='src:b', score=1.5)
        c = replace(a, source_kind='archive', source_revision='archive-revision',
                    source_authority={'archive': 'example'}, source_row_id='src:c')
        result = federate_search((('a', lambda: [a, b]), ('b', lambda: [c])), (),
                                 catalog_sha256='d'*64, limit=2, grouped=True)
        identities = {'a': 'a'*64, 'b': 'b'*64}
        payload = _grouped_payload(result, identities, 2)
        self.assertEqual(payload['grouping']['occurrence_encoding'], 'representative_delta_v1')
        def full(member):
            return {'candidate_id': member.candidate_id, 'source_id': member.source_id,
                    'artifact_identity': identities[member.source_id], 'local_rank': member.local_rank,
                    **{k: v for k, v in _search_hit_dict(member.hit).items() if k != 'text'}}
        for representative, group, encoded in zip(result.hits, result.groups, payload['groups'], strict=True):
            base = full(representative)
            decoded = [{**{k: v for k, v in base.items() if k not in row.get('omit', [])},
                        **row['overrides']} for row in encoded['occurrences']]
            self.assertEqual(decoded, [full(member) for member in group])
            self.assertEqual(encoded['occurrences'][0], {'overrides': {}})
        self.assertEqual(len(payload['groups'][0]['occurrences']), 3)
