"""Opt-in provider test on a NEW disposable database, never the live graph DB.

No provisioning, credential rotation, catalog writes or automatic teardown.
Credentials are supplied via the environment, never printed.
"""
import argparse
import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

from layerbase_intake import create_graph, verify
from remote_frontier import compact_graph_tables
from runtime_layerbase import connection_options, layerbase_connection

from theseus_repo_search.accepted_catalog import AcceptedCorpus

EDGE = ('value_dependency', 'ELABORATED_DEPENDENCY', 'lean')
FRONTIER = ('SELECT source_id, target_id, relation, evidence_grade, producer '
            'FROM edges WHERE source_id IN (?) '
            'ORDER BY relation, target_id, source_id, producer LIMIT ?')
PHASES = {'initial': (None, 1, 2), 'reader-rotated': (2, 3), 'producer-rotated': (3, 4)}


def endpoint(options):
    return tuple(options[k] for k in ('host', 'port', 'dbname'))


def target_options(writer_dsn, reader_dsn, database):
    writer, reader = connection_options(writer_dsn), connection_options(reader_dsn)
    if (endpoint(writer) != endpoint(reader) or writer['dbname'] != database
            or writer['user'] == reader['user'] or database in ('repo-search-graphs', '0f1ef3d1-8abb-4fe3-9896-59ecb6424444')):
        raise ValueError('expected distinct logins for the same disposable database')
    return writer, reader


def fixture(run, generation, root):
    if not re.fullmatch(r'[0-9a-f]{32}', run) or type(generation) is not int or not 1 <= generation <= 4:
        raise ValueError('invalid fixture generation')
    source_id = 'layerbase-reader-test-' + run
    nodes = root / f'nodes-{generation}.csv'
    edges = root / f'edges-{generation}.csv'
    names = ['A', 'B'] if generation == 1 else ['A', 'B', 'C']
    nodes.write_text('node_key,id\n' + ''.join(f'{i},lean:{n}\n' for i, n in enumerate(names, 1)))
    rows = [(1, 2)] if generation == 1 else [(1, 2), (1, 3)]
    if generation >= 3:
        rows.append((2, 3))
    if generation == 4:
        rows.append((3, 1))
    edges.write_text('source_key,target_key,relation,evidence_grade,producer\n' + ''.join(
        f'{a},{b},{",".join(EDGE)}\n' for a, b in rows))
    pin = hashlib.sha256(nodes.read_bytes() + edges.read_bytes()).hexdigest()
    identity = hashlib.sha256(f'{source_id}:{generation}:{pin}'.encode()).hexdigest()
    item = AcceptedCorpus(source_id, 'synthetic-only', 'unused', 'unused',
                          'producer/sources/synthetic.json', identity, pin,
                          split_projection_sha256=pin)
    return item, [nodes, edges]


@contextmanager
def raw_connection(options, *, autocommit):
    # The production adapter deliberately redacts errors; the acceptance probe
    # needs SQLSTATE to distinguish permission denial from a broken connection.
    import certifi
    import psycopg
    with psycopg.connect(**options, sslmode='verify-full', sslrootcert=certifi.where(),
                         connect_timeout=8, autocommit=autocommit, prepare_threshold=None) as conn:
        yield conn


def check_denial(conn, statement, params):
    try:
        conn.execute(statement, params)
    except Exception as exc:  # noqa: BLE001 - only explicit SQLSTATE counts; unknown errors fail closed.
        state = getattr(exc, 'sqlstate', None)
        if state in ('42501', '25006'):
            return state
        raise RuntimeError('write rejection was not a verified permission denial') from None
    raise RuntimeError('reader write unexpectedly allowed')


def verify_generation(dsn, options, item, files, *, connect=raw_connection):
    with connect(options, autocommit=True) as conn:
        counts = verify(conn, item, files)
    expected = [('lean:A', 'lean:B', *EDGE)]
    if counts[0] == 3:
        expected.append(('lean:A', 'lean:C', *EDGE))
    # Use the actual MCP graph adapter, not merely a SQL row count.
    with layerbase_connection(dsn)(item, None) as graph:
        if graph.execute(FRONTIER, ('lean:A', 10)).fetchall() != expected:
            raise RuntimeError('MCP frontier parity mismatch')
    return counts


def publish(writer, item, files, *, connect=raw_connection):
    names = compact_graph_tables(item)
    with connect(writer, autocommit=False) as conn:
        existing = conn.execute('SELECT table_name FROM information_schema.tables '
                                'WHERE table_schema=\'public\' AND table_name IN (%s,%s,%s)', names).fetchall()
        if existing:
            raise RuntimeError('fixture already exists; choose a fresh run ID')
        create_graph(conn, item, files)
        verify(conn, item, files)
    with connect(writer, autocommit=True) as conn:
        return verify(conn, item, files)


def denial_checks(reader, writer, item, files, *, connect=raw_connection):
    nodes, edges, _ = compact_graph_tables(item)
    checks = (
        ('insert', f'INSERT INTO public.{nodes} VALUES (%s,%s)', (999, 'lean:denied')),
        ('update', f'UPDATE public.{nodes} SET id=%s WHERE node_key=%s', ('lean:denied', 1)),
        ('delete', f'DELETE FROM public.{edges} WHERE source_key=%s', (1,)),
    )
    states = {}
    for label, statement, params in checks:
        with connect(reader, autocommit=False) as conn:
            # Prove this is a working reader session before issuing the write.
            verify(conn, item, files)
            try:
                states[label] = check_denial(conn, statement, params)
            finally:
                conn.rollback()
        with connect(writer, autocommit=True) as conn:
            verify(conn, item, files)
    return states


def retired_credential(old, current, other, *, connect=raw_connection):
    if (endpoint(old) != endpoint(current) or old['user'] != current['user']
            or old['password'] == current['password'] or old['user'] == other['user']):
        raise ValueError('old credential must be the same rotated login with a different password')
    opened = False
    try:
        with connect(old, autocommit=True):
            opened = True
    except Exception as exc:  # noqa: BLE001 - only explicit SQLSTATE counts; unknown errors fail closed.
        # A query or session-close failure after login cannot prove revocation.
        if not opened and getattr(exc, 'sqlstate', None) in ('28000', '28P01'):
            return 'DENIED'
        raise RuntimeError('old login rejection not independently classified as authentication denial') from None
    raise RuntimeError('retired credential still works')


def run_phase(phase, run, writer_dsn, reader_dsn, database, old_dsn=None):
    writer, reader = target_options(writer_dsn, reader_dsn, database)
    if phase not in PHASES or (phase == 'initial') != (old_dsn is None):
        raise ValueError('rotation phases require only the immediately retired credential')
    report = {'phase': phase, 'run': run, 'generations': [], 'release_authority': 'NONE'}
    with tempfile.TemporaryDirectory(prefix='rs-reader-fixture-') as tmp:
        root = Path(tmp)
        if old_dsn is not None:
            current, other = (reader, writer) if phase == 'reader-rotated' else (writer, reader)
            report['retired_credential'] = retired_credential(connection_options(old_dsn), current, other)
        previous, *generations = PHASES[phase]
        if previous is not None:
            item, files = fixture(run, previous, root)
            verify_generation(reader_dsn, reader, item, files)
            with raw_connection(writer, autocommit=True) as conn:
                verify(conn, item, files)
        for generation in generations:
            item, files = fixture(run, generation, root)
            counts = publish(writer, item, files)
            if verify_generation(reader_dsn, reader, item, files) != counts:
                raise RuntimeError('writer/reader count mismatch')
            report['generations'].append({'generation': generation, 'identity': item.artifact_identity,
                                          'nodes': counts[0], 'edges': counts[1],
                                          'reader_denials': denial_checks(reader, writer, item, files)})
    return {**report, 'status': 'PASS'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', choices=PHASES, required=True)
    parser.add_argument('--run', required=True, help='same 32 lowercase hex characters for all phases')
    parser.add_argument('--disposable-database', required=True, help='exact database name from the scratch DSNs')
    parser.add_argument('--apply-disposable-fixture', action='store_true', required=True)
    args = parser.parse_args()
    try:
        report = run_phase(args.phase, args.run, os.environ.get('LAYERBASE_TEST_WRITER_DSN'),
                           os.environ.get('LAYERBASE_TEST_READER_DSN'), args.disposable_database,
                           os.environ.get('LAYERBASE_TEST_RETIRED_DSN'))
    except Exception as exc:  # noqa: BLE001 - CLI boundary must not expose credentials.
        # No raw connection messages or secret-bearing configuration in output.
        print(json.dumps({'status': 'UNQUALIFIED', 'error_class': type(exc).__name__,
                          'sqlstate': getattr(exc, 'sqlstate', None), 'phase': args.phase}))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
