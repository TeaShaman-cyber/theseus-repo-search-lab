"""Reconstruct the #341 experimental lexical pilot from its immutable release.

Offline only. Not a split projection, provider migration, or release authority.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from pathlib import Path

from theseus_repo_search.projection import _FTS_STATEMENT, _V1_SCHEMA_STATEMENTS

ARCHIVE_NAME = "poincare-proof-endpoints-accepted.tar.gz"
OUTPUT_NAME = "pilot.sqlite"
PIN = "18cfe03363dbed559f00b79c97e3a82cb387c770c208c3b5751f129fa2ef3797"
ARCHIVE_SHA256 = "bf806a3d91e773016101a4a1c91628e719548057f01aef6085b7ab754cf83bfd"
EXPECTED_ROWS = 84754
EXPECTED_CHARS = 125478405
EXPECTED_NODES = 112
PROFILE = "repo-search-layerbase-lexical-pilot-v1"
RANGES = (
    (10000, "5e55081cb7596c4c2f3cf4edf15bc03557d67518959f55a06fbf146a2dea7823"),
    (20000, "b52fb8254c31dbf8a35e2de63378de378d543511e497a8d707a3d5140224c5d0"),
    (30000, "2142729d843bd5309ad16981f23cf4665ab29429547479d5dcb2f61473b77a18"),
    (40000, "d9a6dc79bd03746574e5283b337ad50b16179dc228a77e145f6451126fef1ddd"),
    (50000, "669da020bceb8495349e62f2c567695e644921af4122c96d5361f058764a017c"),
    (60000, "3f0f55b45e00c86338bfeb925b9d439477677be64b4365309481221479e1acd4"),
    (70000, "d563d9aa54bd10e3b0cfe7dba995bc4c6465333ab1d9d955dd85beb0567e881f"),
    (80000, "b8b51ea1161e481b8bbd344b280dcc4289cff2fe2664e2d4aa904bb028fe145b"),
    (84754, "189f801f1e9868b6de821942ab9318835a55af84b94d023e66f0ee2f5c656d20"),
)
SOURCE_FIELDS = ("id", "source_commit", "source_path", "source_start_line",
                 "source_end_line", "declaration_hint", "text", "content_sha256")
NODE_FIELDS = ("id", "name", "kind", "module", "source_path", "source_start_line",
               "source_end_line", "source_commit")
MEMBERS = {"artifact/manifest.json", "artifact/nodes.jsonl", "artifact/sources.jsonl"}


def populate(db, stream, expected_rows, pin):
    for ddl in (*_V1_SCHEMA_STATEMENTS[:2], _V1_SCHEMA_STATEMENTS[4], _FTS_STATEMENT):
        db.execute(ddl)
    seen = set()
    manifest = None
    source_count = 0
    with tarfile.open(fileobj=stream, mode="r|gz") as archive:
        for member in archive:
            if member.name not in MEMBERS:
                continue
            if member.name in seen or not member.isfile():
                raise ValueError("invalid lexical archive member")
            seen.add(member.name)
            payload = archive.extractfile(member)
            if payload is None:
                raise ValueError("missing member payload")
            with payload:
                if member.name == "artifact/manifest.json":
                    manifest = json.load(payload)
                elif member.name == "artifact/nodes.jsonl":
                    db.executemany("INSERT INTO nodes VALUES (?,?,?,?,?,?,?,?)",
                                   (tuple(row[k] for k in NODE_FIELDS)
                                    for row in map(json.loads, payload)))
                else:
                    for source_count, line in enumerate(payload, 1):
                        row = json.loads(line)
                        if source_count > expected_rows:
                            raise ValueError("unexpected source count")
                        # Historical pilot imported every fourth archive row first.
                        rowid = (source_count // 4 if source_count % 4 == 0 else
                                 expected_rows // 4 + source_count - source_count // 4)
                        db.execute("INSERT INTO sources(rowid,id,source_commit,source_path,"
                                   "source_start_line,source_end_line,declaration_hint,text,content_sha256)"
                                   " VALUES (?,?,?,?,?,?,?,?,?)",
                                   (rowid, *(row[k] for k in SOURCE_FIELDS)))
    if seen != MEMBERS or source_count != expected_rows or manifest is None:
        raise ValueError("unexpected archive coverage")
    if manifest["schema"] != "theseus.repo-index.v1":
        raise ValueError("unexpected manifest schema")
    if db.execute("SELECT count(*) FROM nodes").fetchone() != (manifest["counts"]["nodes"],):
        raise ValueError("node count mismatch")
    db.executemany("INSERT INTO meta VALUES (?,?)", (
        ("artifact_identity", pin), ("source_commit", manifest["source"]["commit"]),
        ("root_modules", json.dumps(manifest["scope"]["root_modules"], separators=(",", ":"), ensure_ascii=False)),
        ("dependency_boundary", manifest["scope"]["dependency_boundary"]),
        ("producer.kind", manifest["producer"]["kind"]),
        ("created_from_authoritative_commit", json.dumps(manifest["created_from_authoritative_commit"])),
        ("projection_profile", PROFILE),
    ))
    db.execute("INSERT INTO sources_fts(sources_fts) VALUES('rebuild')")
    db.execute("INSERT INTO sources_fts(sources_fts,rank) VALUES('integrity-check',1)")


def range_digest(db, after, until):
    digest = hashlib.sha256()
    for row in db.execute("SELECT rowid,* FROM sources WHERE rowid>? AND rowid<=? ORDER BY rowid",
                          (after, until)):
        digest.update(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()+b"\n")
    return digest.hexdigest()


def recover(workspace: Path) -> dict:
    """Replay only the fixed files in a private, operator-selected workspace."""
    archive_path = workspace / ARCHIVE_NAME
    output = workspace / OUTPUT_NAME
    if archive_path.is_symlink() or not archive_path.is_file():
        raise ValueError("expected regular input archive, not a symlink")
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    with archive_path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_SHA256:
            raise ValueError("archive digest mismatch")
        stream.seek(0)
        with tempfile.TemporaryDirectory(prefix=".poincare-pilot-", dir=output.parent) as tmp:
            candidate = Path(tmp) / "pilot.sqlite"
            with closing(sqlite3.connect(candidate)) as db, db:
                populate(db, stream, EXPECTED_ROWS, PIN)
                if (db.execute("SELECT count(*),sum(length(text)) FROM sources").fetchone()
                        != (EXPECTED_ROWS, EXPECTED_CHARS)
                        or db.execute("SELECT count(*) FROM nodes").fetchone() != (EXPECTED_NODES,)):
                    raise ValueError("pilot counts mismatch")
                after = 0
                for until, expected in RANGES:
                    if range_digest(db, after, until) != expected:
                        raise ValueError("historical row digest mismatch")
                    after = until
                if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise ValueError("quick_check failed")
            # Atomic no-clobber publication of the local file, after validation.
            os.link(candidate, output)
    return {"status": "LOCAL_PILOT_REPLAY_PASS", "artifact_identity": PIN,
            "archive_sha256": ARCHIVE_SHA256, "sources": EXPECTED_ROWS,
            "nodes": EXPECTED_NODES, "text_chars": EXPECTED_CHARS,
            "historical_ranges": len(RANGES), "profile": PROFILE, "release_authority": "NONE"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    print(json.dumps(recover(Path.cwd()), sort_keys=True))


if __name__ == "__main__":
    main()
