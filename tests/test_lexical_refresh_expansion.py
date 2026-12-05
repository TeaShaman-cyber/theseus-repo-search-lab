"""Bound the follow-up qualification to two reviewed corpus profiles."""
import json
import unittest
from pathlib import Path


class LexicalRefreshExpansionTests(unittest.TestCase):
    def test_explicit_profiles_and_historical_coverage(self):
        profiles = json.loads(Path('producer/pilots/lexical-refresh-expansion.json').read_text())
        self.assertEqual(set(profiles), {'veil', 'clrs-lean'})
        for source, count in (('veil', 108), ('clrs-lean', 1038)):
            with self.subTest(source=source):
                pin = profiles[source]
                self.assertEqual(pin['added_bindings'], count)
                for key in ('baseline_identity', 'candidate_identity', 'baseline_fingerprint', 'archive_sha256', 'receipt_sha256'):
                    self.assertRegex(pin[key], r'^[0-9a-f]{64}$')
                self.assertNotEqual(pin['baseline_identity'], pin['candidate_identity'])
                self.assertEqual(pin['baseline_tag'], f"accepted-artifact/{source}/{pin['baseline_identity'][:16]}")
                self.assertEqual(pin['source_descriptor'], f'producer/sources/{source}.json')
                self.assertTrue(Path(pin['runner_config']).is_file())
                plan = json.loads(Path(pin['coverage_plan']).read_text())
                self.assertGreaterEqual(len(plan['witnesses']), 3)
                self.assertTrue(pin['recovered_root'].startswith('lean:'))
                self.assertTrue(pin['recovered_path'].endswith('.lean'))

    def test_workflow_independence_and_no_release_authority(self):
        workflow = Path('.github/workflows/lexical-refresh-expansion.yml').read_text()
        prepare, consume = workflow.split('  consume:\n', 1)
        self.assertIn('permissions:\n  contents: read', workflow)
        self.assertEqual(workflow.count('source: [veil, clrs-lean]'), 2)
        self.assertNotIn('contents: write', workflow)
        self.assertNotIn('lake build', workflow)
        self.assertNotIn('gh release create', workflow)
        self.assertIn('gh release verify-asset', prepare)
        self.assertIn('sha256sum --check', prepare)
        self.assertIn('needs: prepare', consume)
        self.assertIn('test ! -e _target/source', consume)
        self.assertNotIn('producer_guard.py checkout', consume)
        self.assertNotIn('GH_TOKEN:', consume)
        self.assertIn('cmp', consume)
        self.assertIn('write_consumer_receipt.py', consume)
        self.assertIn('release_authority:"NONE"', consume)
        for job in (prepare, consume):
            self.assertIn('compare_lexical_refresh.py', job)
            self.assertIn('replay_queued_intake.py', job)
            self.assertIn('replay_intake_coverage.py', job)
            self.assertIn('recovered_root', job)
