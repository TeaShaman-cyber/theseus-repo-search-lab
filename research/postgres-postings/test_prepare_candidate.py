"""Exercise real package recovery and split/CSV preparation, without a provider."""
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from prepare_accepted import prepare_candidate

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256, corpus_payload
from theseus_repo_search.intake_candidate import SCHEMA
from theseus_repo_search.projection import build_projection
from theseus_repo_search.split_projection import (
    build_split_projection,
    split_projection_sha256,
)


class PrepareCandidateTests(unittest.TestCase):
    def test_exact_package_and_split_prepare_without_activating_candidate(self):
        from tests.test_multicorpus import MultiCorpusCacheTests

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            catalog, repo, _, _, assets, fake_gh, count = MultiCorpusCacheTests()._fixture(root)
            full = root / 'reference.sqlite'
            fingerprint = build_projection(root / 'artifact', full)
            split = build_split_projection(full, root / 'reference-split', fingerprint)
            item = replace(catalog.corpora[0], split_projection_sha256=split_projection_sha256(split))
            previous = replace(item, artifact_identity='a'*64, split_projection_sha256='b'*64,
                               release_tag=f'accepted-artifact/{item.source_id}/'+ 'a'*16)
            active = replace(catalog, corpora=(previous,))
            path = repo / 'producer/accepted-corpora.json'
            path.write_text(json.dumps({'schema': active.schema, 'release_repository': active.release_repository,
                                        'corpora': [corpus_payload(previous)]}))
            before = path.read_bytes()
            registry = repo / 'producer/intake-candidates'
            registry.mkdir()
            candidate_path = registry / (item.source_id + '.json')
            payload = {'schema': SCHEMA, 'base_catalog_sha256': accepted_catalog_sha256(active),
                       'replaces_artifact_identity': previous.artifact_identity,
                       'shard_id': '01', 'corpus': corpus_payload(item)}
            candidate_path.write_text(json.dumps(payload))
            work = root / 'work'
            work.mkdir()
            with patch.dict(os.environ, {'FAKE_GH_ASSETS': str(assets), 'FAKE_GH_COUNT': str(count)}):
                candidate = prepare_candidate(repo, work, item.source_id, gh_executable=str(fake_gh))
            self.assertEqual(candidate.item, item)
            report = json.loads((work / 'stage/manifest.json').read_text())
            self.assertEqual(report['artifact_identity'], item.artifact_identity)
            self.assertEqual(report['split_pin'], item.split_projection_sha256)
            self.assertGreater(report['documents'], 0)
            self.assertTrue((work / 'baseline.json').is_file())
            self.assertEqual(path.read_bytes(), before)
            bad = root / 'bad'
            bad.mkdir()
            payload['corpus']['split_projection_sha256'] = '0'*64
            candidate_path.write_text(json.dumps(payload))
            with (patch.dict(os.environ, {'FAKE_GH_ASSETS': str(assets), 'FAKE_GH_COUNT': str(count)}),
                  self.assertRaisesRegex(ValueError, 'logical split')):
                prepare_candidate(repo, bad, item.source_id, gh_executable=str(fake_gh))
            self.assertFalse((bad / 'stage').exists())
            self.assertEqual(path.read_bytes(), before)
