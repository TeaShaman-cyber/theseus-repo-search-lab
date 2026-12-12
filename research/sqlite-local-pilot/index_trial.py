import hashlib
import json
import shutil
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

OLD = "SELECT id FROM nodes WHERE id LIKE ? ORDER BY id"
NEW = "SELECT id FROM nodes WHERE rs_reverse_ascii(id)>=? AND rs_reverse_ascii(id)<? AND id LIKE ? ORDER BY id"
FOLD = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def rev(s):
    return s.translate(FOLD)[::-1]


def connect(p, *, write=False):
    c = sqlite3.connect(
        p if write else p.as_uri() + "?mode=ro&immutable=1", uri=not write
    )
    c.create_function("rs_reverse_ascii", 1, rev, deterministic=True)
    return c


def args_for(pattern):
    if not pattern.startswith("%.") or any(c in pattern[2:] for c in "%_\x00"):
        return None
    prefix = rev(pattern[1:])
    assert prefix.endswith(".")
    return prefix, prefix[:-1] + "/", pattern


class Indexed:
    def __init__(self, c):
        self.c = c

    def execute(self, s, p=()):
        if s == OLD and (a := args_for(p[0])) is not None:
            return self.c.execute(NEW, a)
        return self.c.execute(s, p)


def plans(c):
    return {
        k: c.execute("EXPLAIN QUERY PLAN " + s, p).fetchall()
        for k, s, p in [
            ("suffix", NEW, args_for("%.Example")),
            ("name", "SELECT id FROM nodes WHERE name = ? ORDER BY id", ("Example",)),
            (
                "source",
                "SELECT id FROM sources WHERE source_path=? AND source_start_line=? AND source_end_line=?",
                ("file", 1, 2),
            ),
        ]
    }


def assert_plans(c):
    assert all(
        any("SEARCH" in r[-1] and "rs_" in r[-1] for r in rows)
        for rows in plans(c).values()
    ), plans(c)


def install(c):
    assert c.execute("PRAGMA encoding").fetchone() == ("UTF-8",)
    assert c.execute(
        "SELECT count(*) FROM nodes WHERE instr(id,char(0))>0"
    ).fetchone() == (0,)
    with c:
        c.execute("CREATE INDEX rs_suffix_idx ON nodes(rs_reverse_ascii(id),id)")
        c.execute("CREATE INDEX rs_name_idx ON nodes(name,id)")
        c.execute(
            "CREATE INDEX rs_source_idx ON sources(source_path,source_start_line,source_end_line,declaration_hint,id)"
        )
    assert_plans(c)


def synthetic():
    with closing(sqlite3.connect(":memory:")) as c:
        c.create_function("rs_reverse_ascii", 1, rev, deterministic=True)
        c.executescript(
            "CREATE TABLE nodes(id TEXT PRIMARY KEY,name TEXT); CREATE TABLE sources(id TEXT PRIMARY KEY,source_path TEXT,source_start_line INTEGER,source_end_line INTEGER,declaration_hint TEXT);"
        )
        ids = [
            "lean:A.Example",
            "lean:B.example",
            "lean:A.é",
            "lean:A.É",
            "lean:A.a_b",
            "lean:A.aXb",
            "lean:A.a%b",
            "lean:A.α.β",
            "lean:A.β",
            "lean:A.\\",
            "lean:A.",
        ]
        c.executemany(
            "INSERT INTO nodes VALUES(?,?)", [(i, i.split(".")[-1]) for i in ids]
        )
        patterns = [
            "%.Example",
            "%.EXAMPLE",
            "%.é",
            "%.É",
            "%.a_b",
            "%.a%b",
            "%.α.β",
            "%.β",
            "%.\\",
            "%.",
            "%.missing",
            "%.\x00",
        ]
        expected = [c.execute(OLD, (p,)).fetchall() for p in patterns]
        try:
            assert_plans(c)
        except AssertionError:
            print("RED: unindexed plan", flush=True)
        else:
            raise AssertionError("unexpected indexed baseline")
        install(c)
        assert [Indexed(c).execute(OLD, (p,)).fetchall() for p in patterns] == expected
        print("GREEN: 12 suffix controls and three index plans", flush=True)


def prepare(w):
    m = json.loads((w / "manifest.json").read_text())
    for name, e in m.items():
        src = w / (name + ".sqlite")
        dst = w / (name + ".indexed.sqlite")
        assert hashlib.file_digest(src.open("rb"), "sha256").hexdigest() == e["sha256"]
        shutil.copyfile(src, dst)
        t = time.monotonic()
        with closing(connect(dst, write=True)) as c:
            install(c)
            assert c.execute("PRAGMA quick_check").fetchone() == ("ok",)
            p = plans(c)
        assert hashlib.file_digest(src.open("rb"), "sha256").hexdigest() == e["sha256"]
        e.update(
            indexed_sha256=hashlib.file_digest(dst.open("rb"), "sha256").hexdigest(),
            indexed_bytes=dst.stat().st_size,
            plans=p,
            build_s=round(time.monotonic() - t, 3),
        )
    (w / "manifest.json").write_text(json.dumps(m, sort_keys=True, indent=2))
    print(
        "prepared",
        len(m),
        "bytes",
        sum(e["bytes"] for e in m.values()),
        "indexed",
        sum(e["indexed_bytes"] for e in m.values()),
    )


if __name__ == "__main__":
    synthetic()
    if len(sys.argv) > 1:
        prepare(Path(sys.argv[1]))
