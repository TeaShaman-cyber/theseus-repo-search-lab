"""Synthetic scale qualification on the existing disposable PostgreSQL service."""
from pathlib import Path

from block_readback import verify_blocks
from export import write_rows
from fixture_traffic import measure
from materialize import HERE, _apply, _copy_in, _readback
from psycopg import sql


def verify_scale(conn, work: Path) -> dict:
    stage = work / 'egress-scale'
    stage.mkdir()
    docs = 16385
    terms = 64
    payload = 'π,\t"quoted"\r\n' + 'Lean theorem αβ ' * 105
    write_rows(stage/'meta.csv', [('artifact_identity','fixture'), ('empty','')])
    write_rows(stage/'nodes.csv', [('a','α','theorem','M',None,None,None,'rev'), ('b','β','theorem','M','',0,1,'rev')])
    write_rows(stage/'sources.csv', ((d,f's{d:05d}','rev','M.lean',d,d+1,None if d%2 else '',payload,str(d)) for d in range(1,docs+1)))
    write_rows(stage/'lengths.csv', ((d,terms) for d in range(1,docs+1)))
    write_rows(stage/'postings.csv', ((f't{t:03d}',d,0,'{1,2,7}') for t in range(terms) for d in range(1,docs+1)))
    schema = 'egress_scale_fixture'
    with conn.transaction(force_rollback=True):
        conn.execute("SET LOCAL statement_timeout='120s'")
        _apply(conn,HERE/'schema-compact.sql',schema)
        _copy_in(conn,stage,schema)
        _apply(conn,HERE/'finish-compact.sql',schema)
        old, old_net = measure(lambda: _readback(conn,stage,schema))
        new, new_net = measure(lambda: verify_blocks(conn,stage,schema,compact=True))
        if old != new['rows'] or old['postings'] != docs*terms:
            raise AssertionError('scale row parity mismatch')
        _, idle = measure(lambda: None)
        # Same row count, distinct NULL vs empty and array order; each mutation rolls back.
        for table, expression, expected in (
            ('nodes', "SET source_path='' WHERE id='a'", 'nodes block digest mismatch'),
            ('nodes', "ALTER COLUMN source_start_line TYPE bigint", 'column type mismatch'),
            ('postings', "SET positions=ARRAY[2,1,7] WHERE term='t000' AND doc=4097", 'postings block digest mismatch'),
        ):
            with conn.transaction(force_rollback=True):
                prefix = 'ALTER TABLE ' if expression.startswith('ALTER') else 'UPDATE '
                conn.execute(sql.SQL(prefix+'{} '+expression).format(sql.Identifier(schema,table)))
                try:
                    verify_blocks(conn,stage,schema,compact=True)
                except ValueError as exc:
                    if str(exc) != expected:
                        raise
                else:
                    raise AssertionError('scale mutation accepted')
    if conn.execute('SELECT to_regnamespace(%s)',(schema,)).fetchone() != (None,):
        raise AssertionError('scale fixture not rolled back')
    return {**new,'csv_oracle_network':old_net,'block_network':new_net,'idle_network':idle,
            'mutations_rejected':3,'synthetic':True,'rollback_verified':True}
