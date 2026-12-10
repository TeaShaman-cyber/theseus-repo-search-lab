"""Versioned physical-shard placement; no credentials or runtime secrets."""
import json
import os
from pathlib import Path
from typing import TypedDict

from theseus_repo_search.accepted_catalog import load_accepted_catalog


class ShardConfig(TypedDict):
    project_id: str
    branch_id: str
    host: str
    sources: tuple[str, ...]


class PlannedSelection(TypedDict):
    shard_id: str
    sources: list[str]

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
SHARD_02_SOURCES = ("openai-navier-stokes", "clrs-lean")
SHARDS: dict[str, ShardConfig] = {
    "01": {
        "project_id": "rough-lab-70955829",
        "branch_id": "br-autumn-cake-bha2lmhw",
        "host": "ep-solitary-bonus-bhhptjtr.c-10.eu-central-1.aws.neon.tech",
        "sources": SHARD_SOURCES,
    },
    "02": {
        "project_id": "floral-mouse-41950151",
        "branch_id": "br-dry-base-bhpgq3sy",
        "host": "ep-long-bonus-bhrafwzu.c-10.eu-central-1.aws.neon.tech",
        "sources": SHARD_02_SOURCES,
    },
    "03": {
        "project_id": "shiny-rain-81805680",
        "branch_id": "br-hidden-haze-bhycc5qd",
        "host": "ep-orange-leaf-bh3cbtvv.c-10.eu-central-1.aws.neon.tech",
        "sources": (
            "anthropic-fermats-last-theorem",
        ),
    },
    "04": {
        "project_id": "lingering-breeze-99394245",
        "branch_id": "br-orange-butterfly-bg5xn02r",
        "host": "ep-hidden-paper-bglef6va.c-9.eu-central-1.aws.neon.tech",
        "sources": (
            "openai-matrix-exponent",
            "openai-prime-gaps-186",
            "anthropic-eth",
        ),
    },
    "05": {
        "project_id": "rough-night-30353435",
        "branch_id": "br-sweet-shadow-bgumcdkl",
        "host": "ep-damp-shadow-bgsz1i0v.c-9.eu-central-1.aws.neon.tech",
        "sources": (
            "openai-euler",
            "leanprover-community-riemann-readable",
        ),
    },
    "06": {
        "project_id": "sparkling-bonus-83149845",
        "branch_id": "br-royal-poetry-bgxbhwfx",
        "host": "ep-falling-surf-bgt82jzi.c-9.eu-central-1.aws.neon.tech",
        "sources": (
            "openai-ten-proofs-gap-cvp",
            "openai-ten-proofs-metric-codes",
            "openai-ten-proofs-quantum-repetition",
        ),
    },
    "07": {
        "project_id": "round-heart-95601270",
        "branch_id": "br-plain-hall-bgn3h2e3",
        "host": "ep-round-voice-bgzicu0p.c-9.eu-central-1.aws.neon.tech",
        "sources": (
            "openai-ten-proofs-connes-rigidity",
            "openai-ten-proofs-ehrhart",
            "openai-ten-proofs-sphere-packing",
            "formal-conjectures-riemann",
        ),
    },
    "08": {
        "project_id": "late-firefly-00307318",
        "branch_id": "br-icy-wind-bhhmsh27",
        "host": "ep-aged-violet-bhcavfpm.c-10.eu-central-1.aws.neon.tech",
        "sources": (
            "openai-ten-proofs-non-sofic",
            "openai-ten-proofs-permanent",
            "openai-ten-proofs-compactness-degeneracy",
            "provenance-lean",
        ),
    },
    "09": {
        "project_id": "steep-butterfly-51595874",
        "branch_id": "br-divine-sunset-bhaei1sr",
        "host": "ep-curly-field-bhou0v04.c-10.eu-central-1.aws.neon.tech",
        "sources": (
            "openai-ten-proofs-multicolor",
            "anthropic-3sum-apsp",
        ),
    },
}
CAPACITY_BYTES = 700 * 1024**2


def shard_config(shard_id: str) -> ShardConfig:
    try:
        return SHARDS[shard_id]
    except KeyError:
        raise ValueError("unknown shard") from None


def _validate(root: Path) -> dict[str, str]:
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    accepted = {item.source_id for item in catalog.corpora if item.split_projection_sha256}
    owner: dict[str, str] = {}
    for shard_id, config in SHARDS.items():
        sources = config["sources"]
        if not isinstance(sources, tuple) or len(set(sources)) != len(sources):
            raise ValueError("invalid shard source assignment")
        for source in sources:
            if source not in accepted or source in owner:
                raise ValueError("shard assignment differs from accepted catalog")
            owner[source] = shard_id
    return owner


def planned_selection(root: Path, selection: str) -> PlannedSelection:
    owner = _validate(root)
    if selection.startswith("shard-"):
        shard_id = selection.removeprefix("shard-")
        config = shard_config(shard_id)
        return {"shard_id": shard_id, "sources": list(config["sources"])}
    assigned_shard = owner.get(selection)
    if assigned_shard is None:
        raise ValueError("source not assigned to a shard")
    return {"shard_id": assigned_shard, "sources": [selection]}


def planned_sources(root: Path, selection: str) -> list[str]:
    return planned_selection(root, selection)["sources"]


def reserve_bytes(sqlite_bytes: int) -> int:
    if sqlite_bytes < 0:
        raise ValueError("invalid projection size")
    return 5 * sqlite_bytes


if __name__ == "__main__":
    result = planned_selection(Path(__file__).resolve().parents[2],
                               os.environ["SOURCE_SELECTION"])
    if os.environ.get("OUTPUT_KIND") == "selection":
        print(json.dumps(result, separators=(",", ":")))
    else:
        print(json.dumps(result["sources"], separators=(",", ":")))
