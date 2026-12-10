"""One-off hosted qualification on the actual accepted Poincare corpus; no Neon."""
import json
import os
from pathlib import Path

from block_readback import verify_blocks
from fixture_traffic import measure
from generation_canary import connection
from materialize import _readback, materialize, stage_manifest
from prepare_accepted import prepare_accepted

from theseus_repo_search.pg_generation import generation_schema


def main():
    if (os.getenv('GITHUB_ACTIONS'),os.getenv('RUNNER_ENVIRONMENT')) != ('true','github-hosted'):
        raise ValueError('hosted disposable fixture required')
    root = Path(__file__).resolve().parents[2]
    work = Path.cwd()
    item = prepare_accepted(root,work,'poincare-proof-endpoints')
    stage = work/'stage'
    baseline = json.loads((work/'baseline.json').read_text())
    with connection() as conn:
        result = materialize(conn,stage,item,baseline)
    if not result['created']:
        raise AssertionError('expected fresh disposable generation')
    identity = result['generation_id']
    if not isinstance(identity, str):
        raise TypeError('missing generation identity')
    schema = generation_schema(identity)
    with connection() as conn, conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        conn.execute("SET LOCAL statement_timeout='300s'")
        old, old_net = measure(lambda: _readback(conn,stage,schema))
    with connection() as conn, conn.transaction():
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        conn.execute("SET LOCAL statement_timeout='300s'")
        compact, compact_net = measure(lambda: verify_blocks(conn,stage,schema,compact=True))
    if old != compact['rows'] or old != result['rows'] or stage_manifest(stage,item) != result['manifest']:
        raise AssertionError('Poincare exact verification differs')
    print(json.dumps({'status':'PASS','source_id':item.source_id,'artifact_identity':item.artifact_identity,
                      'split_pin':item.split_projection_sha256,'generation_id':result['generation_id'],
                      'revision':os.environ['EXPECTED_SHA'],'compact':compact,'csv_network':old_net,
                      'compact_network':compact_net,'independent_readback':True},sort_keys=True))


if __name__ == '__main__':
    main()
