"""Prepare an inactive, indexed SQLite copy from a verified accepted release.

Research only: never changes the catalog, graph, or serving route.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import time
from contextlib import closing
from pathlib import Path

from index_trial import Indexed, connect, install, plans, synthetic

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.multicorpus import ensure_local_corpus
from theseus_repo_search.projection import _fingerprint_rows
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.split_projection import (
    build_split_projection,
    split_projection_sha256,
)

ROOT = Path(__file__).resolve().parents[2]
CONTROLS = [
    ("theorem", "discovery"),
    ("monotone Boolean function", "discovery"),
    ("hitting set transversal", "discovery"),
    ("CovByVAdd", "discovery"),
    ("red black tree", "evidence"),
    ("zzzz_no_hit_401", "discovery"),
    ("curvatureD", "evidence"),
    ("gfp", "discovery"),
]


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(source: str, work: Path) -> None:
    synthetic()
    catalog = load_accepted_catalog(ROOT / "producer/accepted-corpora.json")
    item = next(i for i in catalog.corpora if i.source_id == source)
    work.mkdir(parents=True, exist_ok=False)
    state = ensure_local_corpus(
        catalog, source, repository_root=ROOT, cache_root=work / "cache"
    )
    receipt = build_split_projection(
        state.db_path, work / "split", state.projection_fingerprint
    )
    assert split_projection_sha256(receipt) == item.split_projection_sha256
    base = work / "split/search.sqlite"
    output = work / "output"
    output.mkdir()
    indexed = output / (source + ".indexed.sqlite")
    shutil.copyfile(base, indexed)
    original_hash = file_hash(base)
    assert original_hash == receipt["files"]["search.sqlite"]["sha256"]
    t = time.monotonic()
    with closing(connect(indexed, write=True)) as c:
        install(c)
        assert c.execute("PRAGMA quick_check").fetchone() == ("ok",)
        # Compare every logical source/node/FTS row to the accepted search pin.
        # The canonical schema verifier would correctly reject extra indexes.
        observed = _fingerprint_rows(
            c, (), c.execute("SELECT key,value FROM meta ORDER BY key")
        )
        assert observed == receipt["search_projection_fingerprint"]
        observed_plans = plans(c)
    with closing(connect(base)) as a, closing(connect(indexed)) as b:
        for query, mode in CONTROLS:
            assert search_connection(
                a, query, mode=mode, limit=20
            ) == search_connection(Indexed(b), query, mode=mode, limit=20)
    assert file_hash(base) == original_hash
    if source in {"clrs-lean", "anthropic-fermats-last-theorem"}:
        shutil.copyfile(base, output / (source + ".sqlite"))
    data = {
        "source_id": source,
        "artifact": item.artifact_identity,
        "split_pin": item.split_projection_sha256,
        "search_fingerprint": observed,
        "sha256": original_hash,
        "bytes": base.stat().st_size,
        "indexed_sha256": file_hash(indexed),
        "indexed_bytes": indexed.stat().st_size,
        "plans": observed_plans,
        "controls": len(CONTROLS),
        "build_verify_s": round(time.monotonic() - t, 3),
    }
    (output / "receipt.json").write_text(json.dumps(data, sort_keys=True) + "\n")
    print(json.dumps(data, sort_keys=True))


if __name__ == "__main__":
    prepare(sys.argv[1], Path(sys.argv[2]))
