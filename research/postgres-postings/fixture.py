"""Synthetic parity fixture; never reads an accepted corpus or cloud database."""
import sqlite3
from contextlib import closing
from pathlib import Path

from export import write_rows
from verify import prepare

from theseus_repo_search.pg_postings import extract_postings

CONTROLS = [
    (["left right"], "OR"), (["left", "right"], "AND"),
    (["left", "missing"], "AND"), (["left", "missing"], "OR"),
    (["ζ"], "OR"), (["ζ ζ"], "OR"), (["ζ", "ζ"], "OR"),
    (["foo_bar"], "OR"), (["CAFÉ"], "OR"), (["ℂ"], "OR"),
    (["!!!"], "OR"), (["!!!", "left"], "AND"),
    (["!!!", "left"], "OR"), (["common"], "OR"),
    (["tie"], "OR"),
]


def main() -> None:
    root = Path.cwd()
    split = root / "split"
    stage = root / "stage"
    split.mkdir()
    stage.mkdir()
    db_path = split / "search.sqlite"
    with closing(sqlite3.connect(db_path)) as db:
        db.executescript("""
        CREATE TABLE sources(
          id TEXT PRIMARY KEY, source_path TEXT NOT NULL, source_start_line INTEGER NOT NULL,
          declaration_hint TEXT, text TEXT NOT NULL);
        CREATE VIRTUAL TABLE sources_fts USING fts5(
          declaration_hint,text,content='sources',content_rowid='rowid',tokenize='unicode61');
        """)
        docs = [
            ("cross", "A.lean", 1, "left", "right common"),
            ("within", "B.lean", 1, None, "left right common"),
            ("overflow", "C.lean", 1, None, "ζ " * 403 + "common"),
            ("unicode", "D.lean", 1, None, "foo_bar café ℂ common"),
            ("empty", "E.lean", 1, None, ""),
        ]
        docs += [(f"tie{i:02}", f"T{i:02}.lean", 1, None, "tie common") for i in range(25)]
        db.executemany("INSERT INTO sources VALUES (?,?,?,?,?)", docs)
        db.execute("INSERT INTO sources_fts(sources_fts) VALUES ('rebuild')")
        db.commit()
        write_rows(stage / "meta.csv", [
            ("artifact_identity", "synthetic"), ("projection_profile", "repo-search-split-v1"),
            ("split_projection_sha256", "synthetic"),
        ])
        write_rows(stage / "nodes.csv", [])
        write_rows(stage / "sources.csv", (
            (doc, sid, "fixture", path, line, line, hint, body, "fixture")
            for doc, sid, path, line, hint, body in db.execute(
                "SELECT rowid,* FROM sources ORDER BY rowid")
        ))
        postings, lengths = extract_postings(db)
        write_rows(stage / "postings.csv", (
            (t, d, f, "{" + ",".join(map(str, p)) + "}") for t, d, f, p in postings
        ))
        write_rows(stage / "lengths.csv", sorted(lengths.items()))
    prepare(db_path, root, extra_controls=CONTROLS)


if __name__ == "__main__":
    main()
