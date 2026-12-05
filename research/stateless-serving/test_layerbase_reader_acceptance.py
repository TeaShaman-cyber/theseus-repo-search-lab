"""Offline contract for the provider's disposable two-login fixture."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

from layerbase_reader_acceptance import (
    check_denial,
    fixture,
    target_options,
    verify_generation,
)
from remote_frontier import compact_graph_tables

WRITER = 'postgresql://writer:synthetic@fixture.cloud.layerbase.dev/testdb'
READER = 'postgresql://reader:synthetic@fixture.cloud.layerbase.dev/testdb'
RUN = '0123456789abcdef0123456789abcdef'


class ServerError(Exception):
    def __init__(self, state):
        self.sqlstate = state


class ReaderAcceptanceTests(unittest.TestCase):
    def test_exact_target_and_distinct_logins(self):
        writer, reader = target_options(WRITER, READER, 'testdb')
        self.assertEqual(writer['dbname'], reader['dbname'])
        self.assertNotEqual(writer['user'], reader['user'])
        for w, r, name in ((WRITER, WRITER, 'testdb'),
                           (WRITER, READER.replace('testdb', 'other'), 'testdb'),
                           (WRITER, READER.replace('fixture.cloud', 'else.cloud'), 'testdb'),
                           (WRITER, READER, 'other')):
            with self.subTest(name=name), self.assertRaises(ValueError):
                target_options(w, r, name)

    def test_generations_are_disjoint_and_deterministic(self):
        with tempfile.TemporaryDirectory() as d:
            a, files_a = fixture(RUN, 1, Path(d))
            b, files_b = fixture(RUN, 2, Path(d))
            self.assertNotEqual(a.artifact_identity, b.artifact_identity)
            self.assertFalse(set(compact_graph_tables(a)) & set(compact_graph_tables(b)))
            self.assertEqual(fixture(RUN, 2, Path(d)), (b, files_b))
            self.assertNotEqual(files_a[1].read_bytes(), files_b[1].read_bytes())
            with self.assertRaises(ValueError):
                fixture('bad;sql', 1, Path(d))

    def test_only_explicit_permission_errors_count_as_denial(self):
        for state in ('42501', '25006'):
            session = MagicMock()
            session.execute.side_effect = ServerError(state)
            self.assertEqual(check_denial(session, 'SELECT fixture', ()), state)
        for state in ('08006', '42601', None):
            session = MagicMock()
            session.execute.side_effect = ServerError(state)
            with self.subTest(state=state), self.assertRaises(RuntimeError):
                check_denial(session, 'SELECT fixture', ())
        with self.assertRaisesRegex(RuntimeError, 'unexpectedly allowed'):
            check_denial(MagicMock(), 'SELECT fixture', ())

    def test_generation_requires_parity_and_real_frontier(self):
        with tempfile.TemporaryDirectory() as d:
            item, files = fixture(RUN, 2, Path(d))
            session = MagicMock()
            @contextmanager
            def connect(_options, *, autocommit):
                self.assertTrue(autocommit)
                yield session
            with patch('layerbase_reader_acceptance.verify', return_value=(3, 2)), patch('layerbase_reader_acceptance.layerbase_connection') as factory:
                graph = factory.return_value.return_value.__enter__.return_value
                graph.execute.return_value.fetchall.return_value = [
                    ('lean:A', 'lean:B', 'value_dependency', 'ELABORATED_DEPENDENCY', 'lean'),
                    ('lean:A', 'lean:C', 'value_dependency', 'ELABORATED_DEPENDENCY', 'lean')]
                self.assertEqual(verify_generation(READER, {}, item, files, connect=connect), (3, 2))
                graph.execute.return_value.fetchall.return_value = []
                with self.assertRaisesRegex(RuntimeError, 'frontier'):
                    verify_generation(READER, {}, item, files, connect=connect)

    def test_retired_login_requires_authentication_denial(self):
        from layerbase_reader_acceptance import retired_credential
        old, other = target_options(WRITER, READER, 'testdb')
        new = {**old, 'password': 'rotated'}
        for state in ('28P01', '28000', '08006', None):
            @contextmanager
            def connect(_options, *, autocommit, error_state=state):
                self.assertTrue(autocommit)
                raise ServerError(error_state)
                yield
            with self.subTest(state=state):
                if state in ('28P01', '28000'):
                    self.assertEqual(retired_credential(old, new, other, connect=connect), 'DENIED')
                else:
                    with self.assertRaises(RuntimeError):
                        retired_credential(old, new, other, connect=connect)
        @contextmanager
        def accepted(_options, *, autocommit):
            yield MagicMock()
        with self.assertRaisesRegex(RuntimeError, 'still works'):
            retired_credential(old, new, other, connect=accepted)
        with self.assertRaises(ValueError):
            retired_credential(old, old, other, connect=accepted)
        @contextmanager
        def login_succeeds_but_query_denied(_options, *, autocommit):
            session = MagicMock()
            session.execute.side_effect = ServerError('28000')
            yield session
        with self.assertRaisesRegex(RuntimeError, 'still works'):
            retired_credential(old, new, other, connect=login_succeeds_but_query_denied)

    def test_denial_verifies_reader_before_and_writer_after_each_probe(self):
        from layerbase_reader_acceptance import denial_checks
        with tempfile.TemporaryDirectory() as d:
            item, files = fixture(RUN, 2, Path(d))
            reader, writer = MagicMock(), MagicMock()
            reader.execute.side_effect = ServerError('42501')
            @contextmanager
            def connect(options, *, autocommit):
                self.assertEqual(autocommit, options == 'writer')
                yield writer if autocommit else reader
            with patch('layerbase_reader_acceptance.verify', return_value=(3, 2)) as parity:
                self.assertEqual(denial_checks('reader', 'writer', item, files, connect=connect),
                                 {'insert': '42501', 'update': '42501', 'delete': '42501'})
                self.assertEqual(parity.call_count, 6)
            self.assertEqual(reader.rollback.call_count, 3)

    def test_publication_requires_absent_fixture_and_committed_readback(self):
        from layerbase_reader_acceptance import publish
        with tempfile.TemporaryDirectory() as d:
            item, files = fixture(RUN, 1, Path(d))
            writer = MagicMock()
            writer.execute.return_value.fetchall.return_value = []
            sessions = []
            @contextmanager
            def connect(_options, *, autocommit):
                sessions.append(autocommit)
                yield writer
            with patch('layerbase_reader_acceptance.create_graph') as create, patch('layerbase_reader_acceptance.verify', return_value=(2, 1)):
                self.assertEqual(publish({}, item, files, connect=connect), (2, 1))
                self.assertEqual(sessions, [False, True])
                create.assert_called_once()
                writer.execute.return_value.fetchall.return_value = [('existing',)]
                with self.assertRaisesRegex(RuntimeError, 'already exists'):
                    publish({}, item, files, connect=connect)
                create.assert_called_once()

    def test_initial_and_rotated_phases_use_expected_generations(self):
        from layerbase_reader_acceptance import run_phase
        prior = None
        for phase, old, writer, reader, expected in (
            ('initial', None, WRITER, READER, [1, 2]),
            ('reader-rotated', READER, WRITER, READER.replace('synthetic', 'rotated'), [3]),
            ('producer-rotated', WRITER, WRITER.replace('synthetic', 'rotated'), READER.replace('synthetic', 'rotated'), [4]),
        ):
            with (
                self.subTest(phase=phase),
                patch('layerbase_reader_acceptance.retired_credential', return_value='DENIED') as retired,
                patch('layerbase_reader_acceptance.publish', side_effect=lambda _w, _i, files, **_kw: tuple(
                    len(p.read_text().splitlines()) - 1 for p in files)) as published,
                patch('layerbase_reader_acceptance.verify_generation', side_effect=lambda _d, _o, _i, files: tuple(
                    len(p.read_text().splitlines()) - 1 for p in files)),
                patch('layerbase_reader_acceptance.raw_connection'),
                patch('layerbase_reader_acceptance.verify'),
                patch('layerbase_reader_acceptance.denial_checks', return_value={'insert': '42501', 'update': '42501', 'delete': '42501'}),
            ):
                report = run_phase(phase, RUN, writer, reader, 'testdb', old, prior_receipt=prior)
                prior = report
                self.assertEqual(report['status'], 'PASS')
                self.assertEqual(report['release_authority'], 'NONE')
                self.assertEqual([x['generation'] for x in report['generations']], expected)
                self.assertEqual(published.call_count, len(expected))
                self.assertEqual([x.kwargs['require_empty'] for x in published.call_args_list], [g == 1 for g in expected])
                self.assertEqual(retired.call_count, int(old is not None))
                self.assertNotIn('synthetic', str(report))

    def test_missing_or_unexpected_retired_credential_refused(self):
        from layerbase_reader_acceptance import run_phase
        for phase, old in (('initial', READER), ('reader-rotated', None)):
            with self.subTest(phase=phase), self.assertRaises(ValueError):
                run_phase(phase, RUN, WRITER, READER, 'testdb', old)

    def test_documented_cli_imports_and_fails_closed_without_credentials(self):
        root = Path(__file__).resolve().parents[2]
        env = {k: v for k, v in os.environ.items() if not k.startswith('LAYERBASE_TEST_')}
        env['PYTHONPATH'] = f'{root}:{root / "src"}'
        command = [sys.executable, '-B', 'research/stateless-serving/layerbase_reader_acceptance.py']
        help_result = subprocess.run([*command, '--help'], cwd=root, env=env,
                                     capture_output=True, text=True, timeout=10, check=True)
        self.assertIn('--apply-disposable-fixture', help_result.stdout)
        denied = subprocess.run([*command, '--phase', 'initial', '--run', RUN,
                                 '--disposable-database', 'fixture', '--apply-disposable-fixture'],
                                cwd=root, env=env, capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual(denied.returncode, 1)
        self.assertEqual(json.loads(denied.stdout)['status'], 'UNQUALIFIED')
        self.assertEqual(denied.stderr, '')

    def test_initial_admission_refuses_unrelated_visible_relations(self):
        from layerbase_reader_acceptance import publish
        with tempfile.TemporaryDirectory() as d:
            item, files = fixture(RUN, 1, Path(d))
            writer = MagicMock()
            writer.execute.return_value.fetchall.return_value = [('other_schema', 'unrelated')]
            @contextmanager
            def connect(_options, *, autocommit):
                yield writer
            with patch('layerbase_reader_acceptance.create_graph') as create:
                with self.assertRaisesRegex(RuntimeError, 'not empty'):
                    publish({}, item, files, require_empty=True, connect=connect)
                create.assert_not_called()

    def test_rotation_requires_prior_pass_before_any_connection(self):
        from layerbase_reader_acceptance import run_phase
        for prior in (None, {}, {'status': 'UNQUALIFIED'}, {'status': 'PASS', 'phase': 'initial'}):
            with (
                self.subTest(prior=prior),
                patch('layerbase_reader_acceptance.raw_connection') as connect,
                patch('layerbase_reader_acceptance.retired_credential') as retired,
                self.assertRaises(ValueError),
            ):
                run_phase('reader-rotated', RUN, WRITER, READER.replace('synthetic', 'rotated'),
                          'testdb', READER, prior_receipt=prior)
            connect.assert_not_called()
            retired.assert_not_called()

    def test_receipt_requires_complete_generation_and_exact_target(self):
        from layerbase_reader_acceptance import (
            RECEIPT_SCHEMA,
            target_binding,
            validate_prior_receipt,
        )
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            writer, reader = target_options(WRITER, READER, 'testdb')
            binding = target_binding(writer, reader)
            generations = []
            for generation in (1, 2):
                item, files = fixture(RUN, generation, root)
                nodes, edges = (len(p.read_text().splitlines()) - 1 for p in files)
                generations.append({'generation': generation, 'identity': item.artifact_identity,
                                    'nodes': nodes, 'edges': edges,
                                    'reader_denials': dict.fromkeys(('insert', 'update', 'delete'), '42501')})
            good = {'schema': RECEIPT_SCHEMA, 'phase': 'initial', 'run': RUN,
                    'target_binding': binding, 'status': 'PASS', 'release_authority': 'NONE',
                    'empty_admission': True, 'generations': generations}
            validate_prior_receipt(good, 'reader-rotated', RUN, binding, root)
            for change in (
                {'run': 'f'*32}, {'target_binding': '0'*64}, {'empty_admission': False},
                {'release_authority': 'YES'}, {'generations': generations[:1]},
                {'generations': [generations[0], {**generations[1], 'identity': '0'*64}]},
                {'generations': [generations[0], {**generations[1], 'edges': 99}]},
                {'generations': [generations[0], {**generations[1], 'reader_denials': {'insert': '42501'}}]},
                {'generations': [generations[0], {**generations[1], 'reader_denials':
                    {'insert': '42501', 'update': '08006', 'delete': '42501'}}]},
            ):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    validate_prior_receipt({**good, **change}, 'reader-rotated', RUN, binding, root)
            with self.assertRaises(ValueError):
                validate_prior_receipt(good, 'initial', RUN, binding, root)
