"""Versioned first-shard admission, shared by hosted planner and loader."""
import json
import os
from pathlib import Path

from theseus_repo_search.accepted_catalog import load_accepted_catalog

# Small accepted corpora plus Mathlib foundations/analysis; no automatic
# assignment of newly accepted or oversized corpora.
SHARD_SOURCES = (
    "bignum-memory", "zeta23", "theseus-digamma", "mathlib-order",
    "mathlib-foundations", "mathlib-analysis",
    "formal-conjectures-poincare-statement", "formal-conjectures-rh-equivalents",
    "formal-conjectures-zeta-moments", "formal-conjectures-zeta-zeros",
    "formal-conjectures-bsd", "formal-conjectures-p-vs-np",
    "formal-conjectures-navier-stokes", "sphere-eversion-main",
    "statlean-conformal", "statlean-mixing", "exchangeability-martingale",
    "leanprover-community-flt-regular", "imperial-flt-partial",
    "leanprover-community-con-nf", "annals-challenge-full",
    "annals-challenge-marton", "teorth-pfr", "nikolaou-proof-space",
    "openai-cdc-lean", "openai-edit-distance", "openai-long-gaps",
    "anthropic-vp-vnp", "decreasing-diagrams-complete", "fixing-the-fixpoint",
    "lentil", "lnsym-memory", "radix-memory", "veil",
)
CAPACITY_BYTES = 700 * 1024**2


def planned_sources(root: Path, selection: str) -> list[str]:
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    accepted = {item.source_id for item in catalog.corpora if item.split_projection_sha256}
    if len(set(SHARD_SOURCES)) != len(SHARD_SOURCES) or set(SHARD_SOURCES) - accepted:
        raise ValueError("shard assignment differs from accepted catalog")
    if selection == "shard-01":
        return list(SHARD_SOURCES)
    if selection in SHARD_SOURCES:
        return [selection]
    raise ValueError("source not assigned to shard 01")


def reserve_bytes(sqlite_bytes: int) -> int:
    if sqlite_bytes < 0:
        raise ValueError("invalid projection size")
    # Conservative planning heuristic, not a proof of provider storage usage.
    return 5 * sqlite_bytes


if __name__ == "__main__":
    print(json.dumps(planned_sources(Path(__file__).resolve().parents[2],
                                     os.environ["SOURCE_SELECTION"]), separators=(",", ":")))
