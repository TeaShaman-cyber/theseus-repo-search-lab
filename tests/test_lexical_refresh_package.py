"""The lexical-refresh workflow is not an unrestricted acceptance source."""
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.package_accepted_artifact import (
    LEXICAL_REFRESH_REF,
    LexicalRefreshInputs,
    _verify_lentil_refresh,
    build_release_package,
)
from tests.test_release_package import _accepted_context, _write_replay
from tests.test_replay_ten_proofs_multicolor import DESCRIPTOR, write_fixture


class LexicalRefreshPackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.artifact = write_fixture(self.root)
        replay = self.root / 'replay.json'
        _write_replay(replay, self.artifact)
        repo, descriptor, runner, consumer, _head = _accepted_context(
            self.root, self.artifact, replay, descriptor_source=DESCRIPTOR,
        )
        self.repo = repo
        self.consumer = consumer
        self.replay = replay
        payload = json.loads(consumer.read_text())
        payload['workflow']['workflow_ref'] = LEXICAL_REFRESH_REF
        consumer.write_text(json.dumps(payload))
        self.args = {'artifact': self.artifact, 'replay': replay,
                     'source_descriptor': descriptor, 'runner_config': runner,
                     'consumer_receipt': consumer, 'repository_root': repo,
                     'archive': self.root / 'new.tar.gz', 'receipt': self.root / 'new.json'}
        self.refresh = LexicalRefreshInputs(self.root / 'old.tar.gz', self.root / 'old.json')

    def test_default_route_refuses_lexical_workflow(self):
        with self.assertRaisesRegex(ValueError, 'acceptance workflow'):
            build_release_package(**self.args)
        self.assertFalse(self.args['archive'].exists())

    def test_explicit_route_cannot_accept_unregistered_corpus(self):
        with self.assertRaisesRegex(ValueError, 'Lentil'):
            build_release_package(**self.args, lexical_refresh=self.refresh)
        self.assertFalse(self.args['archive'].exists())

    def test_explicit_route_must_match_lexical_workflow(self):
        data = json.loads(self.consumer.read_text())
        data['workflow']['workflow_ref'] = 'owner/repo/.github/workflows/lean-source-producer-smoke.yml@refs/heads/main'
        with self.assertRaisesRegex(ValueError, 'exact pilot workflow'):
            _verify_lentil_refresh(inputs=self.refresh, repository_root=self.repo,
                                   artifact=self.artifact,
                                   source_descriptor=self.repo / 'producer/sources/lentil.json',
                                   runner_config=self.repo / 'producer/runners/leandepviz-exact-names.json',
                                   replay=self.replay.read_bytes(), consumer=json.dumps(data).encode())

    def test_lexical_route_cannot_overwrite_baseline_inputs(self):
        self.args['archive'] = self.refresh.archive
        with self.assertRaisesRegex(ValueError, 'overwrite an input'):
            build_release_package(**self.args, lexical_refresh=self.refresh)

    def test_hardlinked_baseline_output_rejected(self):
        self.refresh.archive.write_bytes(b'old')
        os.link(self.refresh.archive, self.args['archive'])
        with self.assertRaisesRegex(ValueError, 'overwrite an input'):
            build_release_package(**self.args, lexical_refresh=self.refresh)
        self.assertEqual(self.refresh.archive.read_bytes(), b'old')

    def test_direct_script_import_chain(self):
        root = Path(__file__).resolve().parents[1]
        # Import using precisely the search path of direct script execution.
        result = subprocess.run([sys.executable, '-B', '-c',
            'import sys; sys.path[0] = "scripts"; import verify_lexical_refresh_qualification'],
            cwd=root, env={**os.environ, 'PYTHONPATH': 'src'}, capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_package_uses_exact_candidate_bytes_verified_before_write(self):
        member = self.artifact / 'sources.jsonl'
        original = member.read_bytes()

        def qualify(**kwargs):
            snapshot = kwargs['artifact']
            self.assertNotEqual(snapshot, self.artifact)
            self.assertEqual((snapshot / member.name).read_bytes(), original)
            member.write_bytes(b'changed after qualification')

        with patch('scripts.package_accepted_artifact._verify_lentil_refresh', side_effect=qualify):
            build_release_package(**self.args, lexical_refresh=self.refresh)
        with tarfile.open(self.args['archive'], 'r:gz') as archive, archive.extractfile('artifact/sources.jsonl') as f:
            self.assertEqual(f.read(), original)

    def test_explicit_source_reference_is_not_supported(self):
        with self.assertRaisesRegex(ValueError, 'source reference'):
            build_release_package(**self.args, lexical_refresh=self.refresh, source_reference=True)


class PinnedLexicalPackageGateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repository = Path(__file__).resolve().parents[1]
        evidence = self.repository / 'producer/pilots/lentil-lexical-refresh-evidence'
        self.pins = json.loads((evidence / 'pins.json').read_text())
        self.blobs = {f'producer/pilots/lentil-lexical-refresh-evidence/{p.name}': p.read_bytes()
                      for p in evidence.glob('*.json')}
        # Historical qualification is immutable; the live catalog may select
        # a later generation. Do not make offline tests depend on that choice.
        self.catalog = {
            'schema': 'theseus.repo-search.accepted-catalog.v1',
            'release_repository': 'TeaShaman-cyber/theseus-repo-search-lab',
            'corpora': [{
                'source_id': 'lentil',
                'release_tag': self.pins['baseline_release_tag'],
                'package_asset': 'lentil-accepted.tar.gz',
                'receipt_asset': 'lentil-release-receipt.json',
                'source_descriptor': 'producer/sources/lentil.json',
                'runner_config': 'producer/runners/leandepviz-exact-names.json',
                'artifact_identity': self.pins['baseline_identity'],
                'fingerprint_sha256': self.pins['baseline_fingerprint_sha256'],
                'split_projection_sha256': 'f6f00895f4dc5f24d84329fc367ffa1aab0dc9601267fed39681bad1998d332b',
            }],
        }
        self.historical_catalog = json.loads(json.dumps(self.catalog))
        self.archive = self.root / 'archive'
        self.receipt = self.root / 'receipt'
        self.archive.write_bytes(b'baseline archive')
        self.receipt.write_bytes(b'baseline receipt')
        self.baseline = {'artifact_identity': self.pins['baseline_identity'],
                         'fingerprint_sha256': self.pins['baseline_fingerprint_sha256'],
                         'evidence': {'declared_corpus_class': 'PARTIAL_PROOF_CORPUS',
                                      'proof_eligibility': 'NOT_PROOF_EVIDENCE'}}
        self.head = 'a' * 40
        self.ancestry = 0
        self.remote_head = self.head
        self.replay = (evidence / 'replay.json').read_bytes()
        self.consumer = (evidence / 'consumer-receipt.json').read_bytes()

    def gate(self):
        def blob(repo, commit, path, label):
            name = path.relative_to(repo).as_posix()
            if name == 'producer/accepted-corpora.json':
                return json.dumps(self.historical_catalog if commit == self.pins['repository_head'] else self.catalog).encode()
            if name.endswith('.yml'):
                return b'workflow'
            return self.blobs[name]
        with (
            patch('scripts.package_accepted_artifact._git_blob', side_effect=blob),
            patch('scripts.package_accepted_artifact.subprocess.check_output', side_effect=[self.head, self.remote_head + '\trefs/heads/main\n']),
            patch('scripts.package_accepted_artifact.subprocess.run') as git,
            patch('scripts.package_accepted_artifact.LEXICAL_BASELINE_ARCHIVE_SHA256', hashlib.sha256(b'baseline archive').hexdigest()),
            patch('scripts.package_accepted_artifact.LEXICAL_BASELINE_RECEIPT_SHA256', hashlib.sha256(b'baseline receipt').hexdigest()),
            patch('scripts.consume_accepted_release.verify_and_extract_release', return_value=self.baseline),
            patch('scripts.verify_lexical_refresh_qualification.verify') as check,
        ):
            git.return_value.returncode = self.ancestry
            _verify_lentil_refresh(inputs=LexicalRefreshInputs(self.archive, self.receipt),
                                   repository_root=self.repository, artifact=self.root / 'candidate',
                                   source_descriptor=self.repository / 'producer/sources/lentil.json',
                                   runner_config=self.repository / 'producer/runners/leandepviz-exact-names.json',
                                   replay=self.replay, consumer=self.consumer)
            check.assert_called_once()
            self.assertEqual(check.call_args.kwargs['candidate_identity'], self.pins['candidate_identity'])

    def test_stale_tracking_ref_rejected(self):
        self.remote_head = 'b' * 40
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.gate()

    def test_exact_pins_delegate_to_full_verifier(self):
        self.gate()

    def test_nonancestor_run_rejected(self):
        self.ancestry = 1
        with self.assertRaisesRegex(ValueError, 'main history'):
            self.gate()

    def test_stale_catalog_rejected(self):
        next(x for x in self.catalog['corpora'] if x['source_id'] == 'lentil')['artifact_identity'] = '0'*64
        with self.assertRaisesRegex(ValueError, 'accepted catalog'):
            self.gate()

    def test_superseded_baseline_rejected_even_with_valid_historical_catalog(self):
        item = self.catalog['corpora'][0]
        item['artifact_identity'] = self.pins['candidate_identity']
        item['release_tag'] = 'accepted-artifact/lentil/' + self.pins['candidate_identity'][:16]
        with self.assertRaisesRegex(ValueError, 'accepted catalog'):
            self.gate()

    def test_wrong_baseline_bytes_rejected(self):
        self.archive.write_bytes(b'other')
        with self.assertRaisesRegex(ValueError, 'asset digest'):
            self.gate()

    def test_wrong_verified_baseline_rejected(self):
        self.baseline['artifact_identity'] = '0'*64
        with self.assertRaisesRegex(ValueError, 'verified baseline'):
            self.gate()

    def test_wrong_replay_rejected(self):
        self.replay += b' '
        with self.assertRaisesRegex(ValueError, 'main-pinned lexical evidence'):
            self.gate()

    def test_wrong_pins_authority_rejected(self):
        self.pins['release_authority'] = 'ACCEPTED'
        self.blobs['producer/pilots/lentil-lexical-refresh-evidence/pins.json'] = json.dumps(self.pins).encode()
        with self.assertRaisesRegex(ValueError, 'unexpected lexical refresh pins'):
            self.gate()

    def test_scientific_evidence_cannot_be_promoted(self):
        for field, value in (("corpus_class", "PROOF_CORPUS"),
                             ("proof_evidence", "CANDIDATE_FOR_PROOF_VERIFICATION"),
                             ("scientific_authority", "ACCEPTED")):
            with self.subTest(field=field):
                original = self.replay
                replay = json.loads(original)
                replay[field] = value
                self.replay = json.dumps(replay).encode()
                self.blobs['producer/pilots/lentil-lexical-refresh-evidence/replay.json'] = self.replay
                try:
                    with self.assertRaises(ValueError):
                        self.gate()
                finally:
                    self.replay = original
                    self.blobs['producer/pilots/lentil-lexical-refresh-evidence/replay.json'] = original
