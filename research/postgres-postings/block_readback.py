"""Ordered SHA-256 block readback for the verified generation loader."""
from __future__ import annotations

import csv
import hashlib
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from psycopg import Connection, sql

BLOCK_ROWS = 4096
COLUMNS = {
    'meta': ('key', 'value'),
    'nodes': ('id', 'name', 'kind', 'module', 'source_path', 'source_start_line', 'source_end_line', 'source_revision'),
    'sources': ('doc', 'id', 'source_revision', 'source_path', 'source_start_line', 'source_end_line', 'declaration_hint', 'text', 'content_sha256'),
    'lengths': ('doc', 'tokens'),
    'postings': ('term', 'doc', 'field', 'positions'),
}
ORDERS = {
    'meta': 'key COLLATE "C"', 'nodes': 'id COLLATE "C"', 'sources': 'doc',
    'lengths': 'doc', 'postings': 'term COLLATE "C",doc,field',
}


# Built-in PostgreSQL type OIDs; ordinary doc is bigint, compact doc is integer.
TYPE_OIDS = {
    'meta': (25,25), 'nodes': (25,25,25,25,25,23,23,25),
    'sources': (20,25,25,25,23,23,25,25,25),
    'lengths': (20,23), 'postings': (25,20,21,1007),
}


def expected_types(table: str, compact: bool) -> tuple[int, ...]:
    return tuple(23 if compact and oid == 20 else oid for oid in TYPE_OIDS[table])


def encode_field(value: str | None) -> bytes:
    if value is None:
        return b'N'
    data = value.encode('utf-8')
    return b'V' + str(len(data)).encode('ascii') + b':' + data


def row_digest(values: Iterable[str | None]) -> bytes:
    return hashlib.sha256(b''.join(map(encode_field, values))).digest()


def block_digests(path: Path, columns: int, *, block_size: int = BLOCK_ROWS) -> Iterator[tuple[int, int, str]]:
    if not 1 <= block_size <= BLOCK_ROWS:
        raise ValueError('invalid block size')
    csv.field_size_limit(2**31 - 1)
    with path.open(newline='', encoding='utf-8') as stream:
        index = count = 0
        digest = hashlib.sha256()
        for row in csv.reader(stream):
            if len(row) != columns:
                raise ValueError('invalid CSV width')
            digest.update(row_digest(None if field == r'\N' else field for field in row))
            count += 1
            if count == block_size:
                yield index, count, digest.hexdigest()
                index += 1
                count = 0
                digest = hashlib.sha256()
        if count:
            yield index, count, digest.hexdigest()


def block_statement(schema: str, table: str) -> sql.Composed:
    fields = COLUMNS[table]
    encoded = [sql.SQL("CASE WHEN {c} IS NULL THEN convert_to('N','UTF8') ELSE "
                       "convert_to('V'||octet_length(convert_to({c}::text,'UTF8'))::text||':'||{c}::text,'UTF8') END")
               .format(c=sql.Identifier(field)) for field in fields]
    return sql.SQL("""WITH hashed AS (
        SELECT row_number() OVER (ORDER BY {order})-1 AS n,
               sha256({row}) AS digest FROM {table}
    ) SELECT n/{size} AS block, count(*), encode(sha256(string_agg(digest,''::bytea ORDER BY n)),'hex')
      FROM hashed GROUP BY n/{size} ORDER BY block LIMIT %s""").format(
        order=sql.SQL(ORDERS[table]), row=sql.SQL('||').join(encoded),
        table=sql.Identifier(schema, table), size=sql.Literal(BLOCK_ROWS))


def verify_columns(conn: Connection[Any], schema: str, table: str, *, compact: bool) -> None:
    with conn.cursor() as cur:
        cur.execute(sql.SQL('SELECT * FROM {} LIMIT 0').format(sql.Identifier(schema, table)))
        if tuple(col.name for col in cur.description or ()) != COLUMNS[table]:
            raise ValueError('column identity mismatch')
        if tuple(col.type_code for col in cur.description or ()) != expected_types(table, compact):
            raise ValueError('column type mismatch')


def verify_local_rows(conn: Connection[Any], stage: Path, schema: str, *, compact: bool = False) -> dict[str, int]:
    """Exact typed, ordered COPY readback for the co-located loader only."""
    counts: dict[str, int] = {}
    csv.field_size_limit(2**31 - 1)
    for table, fields in COLUMNS.items():
        verify_columns(conn, schema, table, compact=compact)
        columns = sql.SQL(',').join(
            sql.SQL('{}::text').format(sql.Identifier('src', field)) for field in fields)
        # Qualify the underlying sort keys: ORDER BY doc would resolve to doc::text.
        order = sql.SQL(',').join(sql.SQL('src.' + key) for key in ORDERS[table].split(','))
        statement = sql.SQL('COPY (SELECT {} FROM {} AS src ORDER BY {}) TO STDOUT').format(
            columns, sql.Identifier(schema, table), order)
        count = 0
        with (stage / (table + '.csv')).open(newline='', encoding='utf-8') as stream, conn.cursor().copy(statement) as copy:
            copy.set_types(['text'] * len(fields))
            for expected, observed in zip(csv.reader(stream), copy.rows(), strict=True):
                if tuple(None if field == r'\N' else field for field in expected) != observed:
                    raise ValueError(f'{table} row mismatch')
                count += 1
        counts[table] = count
    return counts


def verify_blocks(conn: Connection[Any], stage: Path, schema: str, *, compact: bool = False) -> dict[str, Any]:
    counts: dict[str, int] = {}
    response_blocks = 0
    for table, fields in COLUMNS.items():
        verify_columns(conn, schema, table, compact=compact)
        expected = list(block_digests(stage / (table + '.csv'), len(fields)))
        observed = conn.execute(block_statement(schema, table), (len(expected)+1,)).fetchall()
        if expected != observed:
            raise ValueError(f'{table} block digest mismatch')
        counts[table] = sum(row[1] for row in expected)
        response_blocks += len(observed)
    return {'rows': counts, 'blocks': response_blocks, 'digest_bytes': response_blocks*32,
            'stage_bytes': sum((stage / (t+'.csv')).stat().st_size for t in COLUMNS)}
