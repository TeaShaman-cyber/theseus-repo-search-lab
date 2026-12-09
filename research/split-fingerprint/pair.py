"""Research-only shared row encoding with two unchanged SHA256 streams."""
from __future__ import annotations

import csv
import re
import sqlite3
from hashlib import sha256
from pathlib import Path

from theseus_repo_search import projection
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.projection import (
    _FTS_STATEMENT,
    _V1_SCHEMA_STATEMENTS,
    _V2_SCHEMA_STATEMENTS,
    _canonical_json,
    _hash_json_member,
    _hash_json_rows,
)
from theseus_repo_search.split_projection import (
    NODE_HEADER,
    PROFILE,
    _edge_rows,
    _file_receipts,
    _read_only,
)


class _Both:
    def __init__(self, full, search):
        self.full, self.search = full, search

    def update(self, data):
        self.full.update(data)
        self.search.update(data)


def fingerprint_pair(conn: sqlite3.Connection, edges, metadata, search_metadata) -> tuple[str, str]:
    fts_schema, fts_averages, revision_column = projection._logical_fingerprint_context(conn)
    full, search = sha256(), sha256()
    for d, rows in ((full, edges), (search, ())):
        d.update(b"{")
        _hash_json_member(d, "edges", first=True)
        _hash_json_rows(d, rows)
    digest = _Both(full, search)

    _hash_json_member(digest, "fts_averages", first=False)
    digest.update(_canonical_json(fts_averages))

    _hash_json_member(digest, "fts_docsize", first=False)
    _hash_json_rows(
        digest,
        conn.execute(
            """
            SELECT s.id,hex(d.sz)
            FROM sources_fts_docsize d
            JOIN sources s ON s.rowid=d.id
            ORDER BY s.id
            """
        ),
    )

    _hash_json_member(digest, "fts_postings", first=False)
    _hash_json_rows(
        digest,
        conn.execute(
            """
            SELECT s.id,v.term,v.col,v.offset
            FROM temp.sources_fts_vocab v
            JOIN sources s ON s.rowid=v.doc
            ORDER BY s.id,v.term,v.col,v.offset
            """
        ),
        batch_size=256,
    )

    _hash_json_member(digest, "fts_schema", first=False)
    digest.update(_canonical_json(fts_schema))

    for d, rows in ((full, metadata), (search, search_metadata)):
        _hash_json_member(d, "meta", first=False)
        _hash_json_rows(d, rows)

    _hash_json_member(digest, "nodes", first=False)
    _hash_json_rows(
        digest,
        conn.execute(
            "SELECT id, name, kind, module, source_path, source_start_line, "
            f"source_end_line, {revision_column} FROM nodes ORDER BY id"
        ),
    )

    _hash_json_member(digest, "sources", first=False)
    _hash_json_rows(
        digest,
        conn.execute(
            f"SELECT id, {revision_column}, source_path, source_start_line, "
            "source_end_line, declaration_hint, text, content_sha256 "
            "FROM sources ORDER BY id"
        ),
    )
    digest.update(b"}")
    return full.hexdigest(), search.hexdigest()


def _inspect_pair(root: Path, expected_full: str) -> dict[str, object]:
    if not re.fullmatch(r"[0-9a-f]{64}", expected_full):
        raise ValueError("invalid expected full projection fingerprint")
    conn = _read_only(root / "search.sqlite")
    try:
        schema = conn.execute("PRAGMA table_info(meta)").fetchall()
        if schema != [(0, "key", "TEXT", 0, None, 1), (1, "value", "TEXT", 1, None, 0)]:
            raise ValueError("invalid metadata table schema")
        rows_meta = conn.execute("SELECT key,value FROM meta ORDER BY key").fetchall()
        metadata = dict(rows_meta)
        if len(metadata) != len(rows_meta) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in rows_meta
        ):
            raise ValueError("invalid or duplicate metadata rows")
        # Query semantics depend on collation, constraints, triggers and FTS
        # shadow schemas, not only on row values. Compare the complete schema
        # against a fresh projection of the same supported version.
        statements = _V2_SCHEMA_STATEMENTS if metadata.get("artifact_schema") == "theseus.repo-index.v2" else _V1_SCHEMA_STATEMENTS
        with sqlite3.connect(":memory:") as reference:
            for statement in statements:
                reference.execute(statement)
            reference.execute(_FTS_STATEMENT)
            reference.execute("DROP TABLE edges")
            schema_query = "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
            if conn.execute(schema_query).fetchall() != reference.execute(schema_query).fetchall():
                raise ValueError("split query schema differs from canonical projection")
        if metadata.pop("projection_profile", None) != PROFILE:
            raise ValueError("invalid search-only projection profile")
        identity = metadata.get("artifact_identity", "")
        if not re.fullmatch(r"[0-9a-f]{64}", identity):
            raise ValueError("invalid artifact identity")
        if conn.execute("SELECT name FROM sqlite_master WHERE name='edges'").fetchone() is not None:
            raise ValueError("search-only projection contains edges")
        if conn.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ValueError("invalid search projection")
        ids: dict[int, str] = {}
        with (root / "nodes.csv").open(encoding="utf-8", newline="") as stream:
            rows = csv.reader(stream)
            if tuple(next(rows, [])) != NODE_HEADER:
                raise ValueError("invalid graph node header")
            for k, (row, expected) in enumerate(zip(rows, conn.execute("SELECT id FROM nodes ORDER BY id"), strict=True), 1):
                if row != [str(k), expected[0]]:
                    raise ValueError("graph node dictionary differs from search projection")
                ids[k] = expected[0]
        edges = 0

        def counted_edges():
            nonlocal edges
            for row in _edge_rows(root / "edges.csv", ids):
                edges += 1
                yield row

        actual, search_fp = fingerprint_pair(
            conn, counted_edges(), sorted(metadata.items()),
            sorted({**metadata, "projection_profile": PROFILE}.items()),
        )
        if actual != expected_full:
            raise ValueError("split pair differs from accepted full projection fingerprint")
        sources = conn.execute("SELECT count(*) FROM sources").fetchone()[0]
    finally:
        conn.close()
    return {"profile": PROFILE, "artifact_identity": identity, "full_projection_fingerprint": expected_full,
            "search_projection_fingerprint": search_fp, "nodes": len(ids), "edges": edges,
            "sources": sources, "files": _file_receipts(root)}


def verify_pair(root: Path, expected_full: str) -> dict[str, object]:
    receipt = strict_json_loads((root / "receipt.json").read_text(encoding="utf-8"))
    if not isinstance(receipt, dict) or receipt.get("files") != _file_receipts(root):
        raise ValueError("split file integrity mismatch")
    actual = _inspect_pair(root, expected_full)
    if actual != receipt:
        raise ValueError("split receipt mismatch")
    return actual
