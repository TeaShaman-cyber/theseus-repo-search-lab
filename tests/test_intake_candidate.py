import json
import tempfile
import unittest
from pathlib import Path

from theseus_repo_search.accepted_catalog import (
    accepted_catalog_sha256,
    parse_accepted_catalog,
)
from theseus_repo_search.intake_candidate import load_intake_candidate


def row(source, identity, split):
    return {
        'source_id': source, 'artifact_identity': identity * 64,
        'fingerprint_sha256': 'c' * 64, 'split_projection_sha256': split * 64,
        'release_tag': f'accepted-artifact/{source}/{identity * 16}',
        'package_asset': 'artifact.tar.gz', 'receipt_asset': 'receipt.json',
        'source_descriptor': f'producer/sources/{source}-{identity}.json',
    }


class IntakeCandidateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.catalog_path = self.root / 'producer/accepted-corpora.json'
        self.candidate_path = self.root / 'producer/intake-candidates/sample.json'
        self.candidate_path.parent.mkdir(parents=True)
        self.base = {'schema': 'theseus.repo-search.accepted-catalog.v1',
                     'release_repository': 'owner/repo',
                     'corpora': [row('sample', 'a', '1'), row('other', 'b', '2')]}
        self.catalog_path.write_text(json.dumps(self.base))
        self.active = parse_accepted_catalog(self.base)
        self.payload = {'schema': 'theseus.repo-search.intake-candidate.v1',
                        'base_catalog_sha256': accepted_catalog_sha256(self.active),
                        'replaces_artifact_identity': 'a' * 64,
                        'shard_id': '01', 'corpus': row('sample', 'd', '3')}

    def load(self, payload=None):
        self.candidate_path.write_text(json.dumps(self.payload if payload is None else payload))
        return load_intake_candidate(self.root, 'sample')

    def test_exact_replacement_creates_only_in_memory_candidate_catalog(self):
        before = self.catalog_path.read_bytes()
        candidate = self.load()
        self.assertEqual(candidate.item.artifact_identity, 'd' * 64)
        self.assertEqual(candidate.shard_id, '01')
        self.assertEqual(candidate.catalog.corpora, (candidate.item, self.active.corpora[1]))
        self.assertNotEqual(accepted_catalog_sha256(candidate.catalog), accepted_catalog_sha256(self.active))
        self.assertEqual(self.catalog_path.read_bytes(), before)

    def test_addition_requires_explicit_absent_predecessor(self):
        self.base['corpora'].pop(0)
        self.catalog_path.write_text(json.dumps(self.base))
        payload = {**self.payload, 'base_catalog_sha256': accepted_catalog_sha256(parse_accepted_catalog(self.base))}
        with self.assertRaises(ValueError):
            self.load(payload)
        candidate = self.load({**payload, 'replaces_artifact_identity': None})
        self.assertEqual({i.source_id for i in candidate.catalog.corpora}, {'sample', 'other'})

    def test_rejects_stale_base_or_wrong_predecessor(self):
        for overrides in ({'base_catalog_sha256': '0' * 64}, {'replaces_artifact_identity': None},
                          {'replaces_artifact_identity': 'b' * 64}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.load({**self.payload, **overrides})

    def test_rejects_identity_conflicts_and_unpinned_or_unsafe_release(self):
        corpus = self.payload['corpus']
        for overrides in ({'source_id': 'other'}, {'artifact_identity': 'a' * 64},
                          {'artifact_identity': 'b' * 64, 'release_tag': 'accepted-artifact/sample/' + 'b' * 16},
                          {'split_projection_sha256': None}, {'release_tag': 'latest'},
                          {'package_asset': '../artifact.tar.gz'}, {'receipt_asset': '..'}):
            with self.subTest(overrides=overrides), self.assertRaises((ValueError, TypeError)):
                self.load({**self.payload, 'corpus': {**corpus, **overrides}})

    def test_rejects_unassigned_format_and_special_capacity_shard(self):
        for overrides in ({'shard_id': '10'}, {'shard_id': '99'}, {'schema': 'unknown'}, {'extra': True}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                self.load({**self.payload, **overrides})
        with self.assertRaises(ValueError):
            load_intake_candidate(self.root, '../sample')

    def test_registry_file_must_not_be_symlink(self):
        target = self.candidate_path.with_name('target.json')
        target.write_text(json.dumps(self.payload))
        self.candidate_path.symlink_to(target)
        with self.assertRaises(ValueError):
            load_intake_candidate(self.root, 'sample')
