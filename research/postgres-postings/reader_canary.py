"""Full SearchHit parity against an independently recovered SQLite projection."""
from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

from pg_reader.reader import open_generation, search_generation
from psycopg import Connection

from theseus_repo_search.accepted_catalog import AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.retrieval import search_connection


def verify_reader(conn: Connection[Any], item: AcceptedCorpus, identity: str,
                  source: Path, baseline: dict[str, Any]) -> dict[str, object]:
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as local:
        queries = {" ".join(case["terms"]) for case in baseline["controls"]}
        queries.update(("!!!", "readBytesLE", "readBytesLE readBytesLE", "zzzz_no_hit_401",
                        "FOO_BAR", "missing' OR 1=1", "lean:unknown"))
        queries.update(row[0] for row in local.execute(
            "SELECT id FROM nodes ORDER BY id LIMIT 8"))
        queries.update(row[0] for row in local.execute(
            "SELECT name FROM nodes GROUP BY name HAVING count(*)=1 ORDER BY name LIMIT 8"))
        total = 0
        nonempty = 0
        exact = 0
        lexical = 0
        max_error = 0.0
        for query in sorted(queries):
            for mode in ("discovery", "evidence"):
                for limit in (1, 5, 20, 50):
                    expected = search_connection(local, query, mode=mode, limit=limit)
                    actual = search_generation(conn, item, identity, query, mode=mode, limit=limit)
                    if len(expected) != len(actual):
                        raise AssertionError(f"reader result count differs: {query!r} {mode} {limit}")
                    for want, got in zip(expected, actual, strict=True):
                        if replace(got, score=want.score) != want or not math.isclose(
                            got.score, want.score, rel_tol=1e-12, abs_tol=1e-13
                        ):
                            raise AssertionError(
                                f"reader hit differs: {query!r} {mode} {limit}: "
                                f"{want.source_row_id!r} vs {got.source_row_id!r}"
                            )
                        max_error = max(max_error, abs(got.score - want.score))
                    total += 1
                    if actual:
                        nonempty += 1
                        if actual[0].match_mode == "exact":
                            exact += 1
                        else:
                            lexical += 1
        if not (exact and lexical and 0 < nonempty < total):
            raise AssertionError("insufficient exact, lexical or no-hit coverage")
        wrong = replace(item, split_projection_sha256="0" * 64)
        try:
            search_generation(conn, wrong, identity, "readBytesLE")
        except RepoSearchError as exc:
            if exc.code != "BLOCKED_PROJECTION_INTEGRITY":
                raise
        else:
            raise AssertionError("wrong accepted split pin permitted search")
        for invalid_query, invalid_limit in (("", 5), ("x", 0), ("x", 51)):
            try:
                search_generation(conn, item, identity, invalid_query, limit=invalid_limit)
            except RepoSearchError as exc:
                if exc.code != "BLOCKED_QUERY_BOUNDS":
                    raise
            else:
                raise AssertionError("invalid query permitted")
        with open_generation(conn, item, identity) as (lookup, _):
            try:
                lookup.execute("SELECT unsupported_fixture_statement")
            except RepoSearchError as exc:
                if exc.code != "BLOCKED_QUERY_PROFILE":
                    raise
            else:
                raise AssertionError("unknown lookup accepted")
        try:
            search_generation(conn, item, "0" * 64, "readBytesLE")
        except RepoSearchError as exc:
            if exc.code != "UNAVAILABLE_POSTGRES_CORPUS":
                raise
        else:
            raise AssertionError("missing generation accepted")
    return {"controls": total, "nonempty": nonempty, "exact": exact,
            "lexical": lexical, "max_abs_error": max_error, "wrong_pin_denied": True}
