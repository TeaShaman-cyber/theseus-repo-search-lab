"""Read-only logical/FTS comparison of two libSQL-compatible SQLite snapshots.

This is an acceptance witness, not a migration launcher or release gate.
Physical FTS segment bytes can legitimately differ after an index rebuild.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from contextlib import closing
from itertools import zip_longest
from pathlib import Path

TABLES = (("meta", "key"), ("nodes", "id"), ("sources", "id"))
MATCH = """
SELECT s.id,bm25(sources_fts) AS rank
FROM sources_fts JOIN sources s ON s.rowid=sources_fts.rowid
WHERE sources_fts MATCH ?
ORDER BY rank,s.source_path,s.source_start_line,s.id
LIMIT 20
"""


def compare(source, target, artifact_identity: str, queries: tuple[str, ...]) -> dict:
    if not re.fullmatch(r"[0-9a-f]{64}", artifact_identity):
        raise ValueError("invalid artifact identity")
    for db in (source, target):
        rows = db.execute(
            "SELECT value FROM meta WHERE key='artifact_identity'"
        ).fetchall()
        if rows != [(artifact_identity,)]:
            raise ValueError("artifact identity mismatch")
    counts = {}
    missing = object()
    for table, key in TABLES:
        schema = f"PRAGMA table_info({table})"
        if source.execute(schema).fetchall() != target.execute(schema).fetchall():
            raise ValueError(f"{table} schema mismatch")
        sql = f"SELECT * FROM {table} ORDER BY {key}"
        count = 0
        for expected, observed in zip_longest(
            source.execute(sql), target.execute(sql), fillvalue=missing
        ):
            if expected != observed:
                raise ValueError(f"{table} logical row mismatch")
            count += 1
        counts[table] = count
    fts = "SELECT sql FROM sqlite_schema WHERE type='table' AND name='sources_fts'"
    fts_source = source.execute(fts).fetchall()
    if len(fts_source) != 1 or fts_source != target.execute(fts).fetchall():
        raise ValueError("FTS schema mismatch")
    schema = ("SELECT type,name,tbl_name,sql FROM sqlite_schema "
              "WHERE tbl_name IN ('meta','nodes','sources','sources_fts') ORDER BY type,name")
    if source.execute(schema).fetchall() != target.execute(schema).fetchall():
        raise ValueError("logical schema mismatch")
    hits = []
    for query in queries:
        expected = source.execute(MATCH, (query,)).fetchall()
        observed = target.execute(MATCH, (query,)).fetchall()
        if expected != observed:
            raise ValueError("FTS ordered results or BM25 mismatch")
        hits.append(len(expected))
    if not any(hits):
        raise ValueError("at least one positive FTS control required")
    return {"schema": "theseus.libsql-migration-witness.v1",
            "status": "PASS", "artifact_identity": artifact_identity,
            "counts": counts, "hits": hits,
            "scope": "exact logical rows and selected ordered FTS controls",
            "release_authority": "NONE"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--artifact-identity", required=True)
    parser.add_argument("--query", action="append", required=True)
    args = parser.parse_args()
    if args.source.samefile(args.target):
        parser.error("source and target must be separate snapshots")
    with closing(sqlite3.connect(args.source.resolve().as_uri() + "?mode=ro", uri=True)) as source, closing(
        sqlite3.connect(args.target.resolve().as_uri() + "?mode=ro", uri=True)
    ) as target:
        receipt = compare(source, target, args.artifact_identity, tuple(args.query))
    print(json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
