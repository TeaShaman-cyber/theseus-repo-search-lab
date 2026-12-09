"""Lossless FTS5 lexical projection for the experimental PostgreSQL backend."""
import sqlite3
from collections.abc import Iterator, Sequence
from hashlib import file_digest
from itertools import groupby, pairwise
from pathlib import Path

from .accepted_catalog import AcceptedCorpus
from .split_projection import split_projection_sha256

Posting = tuple[str, int, int, tuple[int, ...]]


def extract_postings(conn: sqlite3.Connection) -> tuple[Iterator[Posting], dict[int, int]]:
    """Consume the returned iterator before using the document lengths.

    The caller owns a consistent, verified SQLite snapshot. No text is
    re-tokenized here: the accepted index defines the token stream.
    """
    lengths = dict(conn.execute("SELECT rowid, 0 FROM sources"))

    def rows() -> Iterator[Posting]:
        conn.execute("CREATE VIRTUAL TABLE temp.pg_posting_vocab USING fts5vocab(main,sources_fts,instance)")
        cursor = conn.execute(
            "SELECT term,doc,col,offset FROM temp.pg_posting_vocab ORDER BY term,doc,col,offset"
        )
        try:
            for (term, doc, col), group in groupby(cursor, key=lambda row: row[:3]):
                positions = tuple(row[3] for row in group)
                if doc not in lengths or col not in ("declaration_hint", "text"):
                    raise ValueError("unexpected posting identity")
                if not positions or positions[0] < 0 or any(a >= b for a, b in pairwise(positions)):
                    raise ValueError("invalid posting positions")
                lengths[doc] += len(positions)
                yield term, doc, 0 if col == "declaration_hint" else 1, positions
        finally:
            cursor.close()
            conn.execute("DROP TABLE temp.pg_posting_vocab")

    return rows(), lengths


def tokenize_phrases(conn: sqlite3.Connection, phrases: Sequence[str]) -> list[list[str]]:
    """Use SQLite's unicode61 instead of approximating it with a PG tokenizer."""
    conn.execute("CREATE VIRTUAL TABLE temp.pg_query_tokens USING fts5(text,tokenize='unicode61')")
    try:
        conn.execute("CREATE VIRTUAL TABLE temp.pg_query_vocab USING fts5vocab(temp,pg_query_tokens,instance)")
        try:
            result = []
            for phrase in phrases:
                conn.execute("DELETE FROM temp.pg_query_tokens")
                conn.execute("INSERT INTO temp.pg_query_tokens(text) VALUES (?)", (phrase,))
                result.append([row[0] for row in conn.execute(
                    "SELECT term FROM temp.pg_query_vocab ORDER BY offset"
                )])
            return result
        finally:
            conn.execute("DROP TABLE temp.pg_query_vocab")
    finally:
        conn.execute("DROP TABLE temp.pg_query_tokens")


def verify_exact_split(item: AcceptedCorpus, root: Path, receipt: dict[str, object]) -> None:
    """Bind all bytes to an accepted, version-controlled coverage receipt.

    This narrow fast path requires exact physical equality. For different
    physical layouts use the existing full split verifier before export.
    The caller must own the private, quiescent input directory.
    """
    if (item.artifact_identity != receipt.get("artifact_identity")
            or item.split_projection_sha256 is None
            or split_projection_sha256(receipt) != item.split_projection_sha256):
        raise ValueError("unaccepted split identity")
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = root / ("search.sqlite" + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            raise ValueError("unverified SQLite sidecar")
    files = receipt.get("files")
    if not isinstance(files, dict) or set(files) != {"search.sqlite", "nodes.csv", "edges.csv"}:
        raise ValueError("invalid split file receipt")
    for name in ("search.sqlite", "nodes.csv", "edges.csv"):
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("invalid split file")
        with path.open("rb") as stream:
            observed = {"sha256": file_digest(stream, "sha256").hexdigest(), "bytes": path.stat().st_size}
        if observed != files[name]:
            raise ValueError("split file identity mismatch")
