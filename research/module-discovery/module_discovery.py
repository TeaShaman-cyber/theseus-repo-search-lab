"""Bounded local metadata candidate discovery; no production query changes."""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from theseus_repo_search.accepted_catalog import (
    AcceptedCorpus,
    accepted_catalog_sha256,
    load_accepted_catalog,
)
from theseus_repo_search.projection import read_projection_provenance
from theseus_repo_search.split_projection import verify_split_projection
from theseus_repo_search.split_turso import split_projection_sha256


def default_cache() -> Path:
    return Path(os.environ.get("REPO_SEARCH_GRAPH_CACHE", str(Path.home() / ".cache/theseus-repo-search")))


def tokens(value: str) -> tuple[str, ...]:
    value = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", value)
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)
    return tuple(re.findall(r"[^\W_]+", value.casefold()))


def contains(haystack: tuple[str, ...], needle: tuple[str, ...]) -> bool:
    return any(haystack[i:i + len(needle)] == needle for i in range(len(haystack) - len(needle) + 1))


def discover(conn: sqlite3.Connection, query: str, *, name: str | None = None,
             module_limit: int = 5, candidate_limit: int = 5) -> dict:
    terms = tokens(query)
    names = tokens(name) if name is not None else ()
    if (not terms or len(query) > 512 or name is not None and (not names or len(name) > 512)
            or not 1 <= module_limit <= 20 or not 1 <= candidate_limit <= 50):
        raise ValueError("invalid metadata query or bounds")
    groups = []
    matched = 0
    for module, count in conn.execute("SELECT module,count(*) FROM nodes GROUP BY module ORDER BY module"):
        if not contains(tokens(module), terms):
            continue
        candidates = []
        total = 0
        for node_id, node_name, path in conn.execute(
            "SELECT id,name,source_path FROM nodes WHERE module=? ORDER BY id", (module,)
        ):
            if names and not contains(tokens(node_name), names):
                continue
            total += 1
            if len(candidates) < candidate_limit:
                candidates.append({"declaration_id": node_id, "name": node_name, "source_path": path})
        if not total:
            continue
        matched += 1
        if len(groups) < module_limit:
            groups.append({"module": module, "module_nodes": count, "matched_candidates": total,
                           "omitted_candidates": total - len(candidates), "candidates": candidates})
    omitted = matched - len(groups)
    status = "UNKNOWN"
    if matched:
        status = "DEGRADED" if omitted or any(g["omitted_candidates"] for g in groups) else "CANDIDATE"
    return {"query": query, "query_tokens": terms, "name_filter": name, "status": status,
            "matched_modules": matched, "omitted_modules": omitted, "modules": groups,
            "boundary": "metadata-only candidates, not semantic relevance or source/edge evidence"}


def discover_cached(item: AcceptedCorpus, cache: Path, catalog_digest: str, query: str, *,
                    name: str | None = None, module_limit: int = 5,
                    candidate_limit: int = 5) -> dict:
    identity = {"source_id": item.source_id, "artifact_identity": item.artifact_identity,
                "split_projection_sha256": item.split_projection_sha256,
                "catalog_sha256": catalog_digest}
    if item.split_projection_sha256 is None:
        raise ValueError("selected split source required")
    root = cache / "split-v1" / item.artifact_identity
    paths = sorted(root.glob("*/receipt.json"))
    if len(paths) != 1:
        return {**identity, "query": query, "status": "UNAVAILABLE",
                "reason": "unique existing split projection required"}
    root = paths[0].parent
    receipt = verify_split_projection(root, root.name)
    if (receipt["artifact_identity"] != item.artifact_identity
            or split_projection_sha256(receipt) != item.split_projection_sha256):
        raise ValueError("split projection differs from accepted catalog")
    with closing(sqlite3.connect((root / "search.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        result = discover(conn, query, name=name, module_limit=module_limit, candidate_limit=candidate_limit)
        provenance = read_projection_provenance(conn)
    return {**result, **identity, "source_kind": provenance.source_kind,
            "source_revision": provenance.source_revision,
            "full_projection_fingerprint": receipt["full_projection_fingerprint"]}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("query")
    p.add_argument("--source", required=True)
    p.add_argument("--catalog", type=Path, default=Path("producer/accepted-corpora.json"))
    p.add_argument("--cache", type=Path, default=default_cache())
    p.add_argument("--name")
    p.add_argument("--module-limit", type=int, default=5)
    p.add_argument("--candidate-limit", type=int, default=5)
    a = p.parse_args()
    catalog = load_accepted_catalog(a.catalog)
    item = next((i for i in catalog.corpora if i.source_id == a.source), None)
    if item is None or item.split_projection_sha256 is None:
        p.error("selected split source required")
    result = discover_cached(item, a.cache, accepted_catalog_sha256(catalog), a.query,
                             name=a.name, module_limit=a.module_limit,
                             candidate_limit=a.candidate_limit)
    print(json.dumps(result, sort_keys=True, ensure_ascii=False))


if __name__ == "__main__":
    main()
