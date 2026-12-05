"""Operator-only COPY intake for the isolated accepted graph database (#341).

No provisioning, overwrite, retirement or deployment. Default is verification.
Run on the governed exe.dev workbench with the existing locked journal driver.
"""
import argparse
import csv
import json
import subprocess
import sys
import tempfile
import time
import urllib.request
from itertools import zip_longest
from pathlib import Path

from remote_frontier import compact_graph_tables
from runtime_layerbase import connect_database, connection_options, load_catalog

from theseus_repo_search.accepted_catalog import (
    accepted_catalog_sha256,
    load_accepted_catalog,
)
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.http_json import request_json
from theseus_repo_search.split_graph_query import _check_cache, _serving_root

DB_ID = "0f1ef3d1-8abb-4fe3-9896-59ecb6424444"
CACHE = Path.home() / ".cache/theseus-repo-search"
ROOT = Path(__file__).resolve().parents[2]
SPECS = (
    ("nodes", "node_key BIGINT NOT NULL,id VARCHAR NOT NULL", "node_key,id", "node_key", {0}),
    ("compact_edges", "source_key BIGINT NOT NULL,target_key BIGINT NOT NULL,relation VARCHAR NOT NULL,evidence_grade VARCHAR NOT NULL,producer VARCHAR NOT NULL", "source_key,target_key,relation,evidence_grade,producer", "source_key,target_key,relation,evidence_grade,producer", {0, 1}),
)


def connect():
    response = request_json(
        urllib.request.Request("https://layerbase.int.exe.xyz/v1/databases/" + DB_ID),
        timeout=10, transport_code="UNAVAILABLE_REMOTE_GRAPH",
        invalid_code="BLOCKED_GRAPH_TARGET", service="Layerbase",
        follow_redirects=False, max_bytes=1024*1024,
    )
    if (not isinstance(response, dict) or response.get("id") != DB_ID
            or response.get("name") != "repo-search-graphs" or response.get("engine") != "duckdb"):
        raise RepoSearchError("BLOCKED_GRAPH_TARGET", "unexpected pilot identity")
    options = connection_options(response.get("connectionString"))
    return connect_database(**options, sslmode="verify-full", connect_timeout=8,
                            prepare_threshold=None)


def export_graph(graph, directory):
    files = []
    for j, (table, _, cols, order, _) in enumerate(SPECS):
        path = directory / f"{j}.csv"
        with path.open("wb") as out:
            subprocess.run(
                ["duckdb", "-no-init", "-readonly", "-csv", str(graph), "-c",
                 f"SELECT {cols} FROM {table} ORDER BY {order}"],
                stdout=out, stderr=subprocess.PIPE, check=True, timeout=30,
            )
        files.append(path)
    return files


def verify(conn, item, files):
    names = compact_graph_tables(item)
    counts = []
    for (table, spec), path in zip(zip(names[:2], SPECS, strict=True), files, strict=True):
        _, _, cols, order, ints = spec
        with path.open(newline="", encoding="utf-8") as f, conn.cursor() as cur:
            local = csv.reader(f)
            if next(local, None) != cols.split(","):
                raise RepoSearchError("BLOCKED_GRAPH_INTEGRITY", "local columns mismatch")
            cur.execute(f"SELECT {cols} FROM public.{table} ORDER BY {order}")
            count = 0
            for expected, actual in zip_longest(local, cur):
                if expected is None or actual is None or tuple(
                    int(x) if j in ints else x for j, x in enumerate(expected)
                ) != actual:
                    raise RepoSearchError("BLOCKED_GRAPH_INTEGRITY", "row parity mismatch")
                count += 1
            counts.append(count)
    observed = conn.execute(
        f"SELECT artifact_identity,split_projection_sha256 FROM public.{names[2]} LIMIT 2"
    ).fetchall()
    if observed != [(item.artifact_identity, item.split_projection_sha256)]:
        raise RepoSearchError("BLOCKED_GRAPH_INTEGRITY", "metadata parity mismatch")
    return tuple(counts)


def ingest(item, cache, connect_db, *, apply=False):
    started = time.monotonic()
    graph = _check_cache(_serving_root(item, cache), item)
    names = compact_graph_tables(item)
    with tempfile.TemporaryDirectory(prefix="rs-layerbase-copy-") as directory:
        files = export_graph(graph, Path(directory))
        with connect_db() as conn:
            existing = conn.execute(
                "SELECT table_name,table_type FROM information_schema.tables "
                "WHERE table_schema='public' AND table_name IN (%s,%s,%s) ORDER BY 1",
                names,
            ).fetchall()
            if existing not in ([], [(n, "BASE TABLE") for n in sorted(names)]):
                raise RepoSearchError("BLOCKED_GRAPH_TARGET", "partial or ambiguous graph target")
            if not existing:
                if not apply:
                    raise RepoSearchError("UNAVAILABLE_REMOTE_GRAPH", "projection not loaded")
                create_graph(conn, item, files)
            counts = verify(conn, item, files)
        with connect_db() as conn:
            if verify(conn, item, files) != counts:
                raise RepoSearchError("BLOCKED_GRAPH_INTEGRITY", "post-commit mismatch")
    return {"source":item.source_id, "status":"REUSED" if existing else "CREATED",
            "parity":"PASS", "nodes":counts[0], "edges":counts[1],
            "ms":round((time.monotonic()-started)*1000)}


def create_graph(conn, item, files):
    names = compact_graph_tables(item)
    for (table, (_, schema, cols, _, _)), path in zip(zip(names[:2], SPECS, strict=True), files, strict=True):
        conn.execute(f"CREATE TABLE public.{table} ({schema})")
        with (
            conn.cursor().copy(f"COPY public.{table} ({cols}) FROM STDIN WITH (FORMAT CSV, HEADER TRUE)") as copy,
            path.open("rb") as f,
        ):
            while chunk := f.read(65536):
                copy.write(chunk)
    conn.execute(f"CREATE TABLE public.{names[2]} (artifact_identity VARCHAR NOT NULL,split_projection_sha256 VARCHAR NOT NULL)")
    conn.execute(f"INSERT INTO public.{names[2]} VALUES (%s,%s)", (item.artifact_identity, item.split_projection_sha256))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="create absent projections only")
    parser.add_argument("sources", nargs="+")
    args = parser.parse_args()
    source = None
    try:
        catalog = load_accepted_catalog(ROOT / "producer/accepted-corpora.json")
        if catalog != load_catalog():
            raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "local and hosted catalogs differ")
        by_name = {i.source_id:i for i in catalog.corpora}
        if len(set(args.sources)) != len(args.sources) or not set(args.sources) <= by_name.keys():
            raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "unknown or duplicate source")
        print(json.dumps({"catalog":accepted_catalog_sha256(catalog), "batch":args.sources,
                          "apply":args.apply}), flush=True)
        for source in args.sources:
            print(json.dumps(ingest(by_name[source], CACHE, connect, apply=args.apply)), flush=True)
    except (RepoSearchError, OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"source":source, "status":"UNQUALIFIED",
                          "code":getattr(exc, "code", "INTAKE_FAILED"),
                          "error_class":type(exc).__name__}), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
