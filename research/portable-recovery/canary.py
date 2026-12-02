"""Independent, explicitly scoped recovery witness; not the production query router."""
import argparse
import hashlib
import json
import resource
import subprocess
import time
from dataclasses import asdict
from pathlib import Path

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256, load_accepted_catalog
from theseus_repo_search.multicorpus import ensure_local_corpus
from theseus_repo_search.retrieval import search

CASES = {
    "theseus-digamma": ("H50.symmetric_digamma_H50_of_nonnegative_mu_zero",
                       "H50.symmetric_real_digamma_midpoint_minimum"),
    "nikolaou-proof-space": ("PD.Primes.E'", "PD.Primes.Aux.missingPrime"),
    "poincare-proof-endpoints": ("PoincareMT.smoothPoincareSkeleton", "PoincareMT.SmoothPoincare"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=CASES)
    parser.add_argument("phase", choices=("cold", "warm"))
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = Path.cwd()
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    item = next(x for x in catalog.corpora if x.source_id == args.source)
    name, neighbor = ("lean:" + s for s in CASES[args.source])
    started = time.monotonic()
    if args.phase == "cold":
        require(not args.cache.exists(), "cold cache already exists")
    state = ensure_local_corpus(catalog, item.source_id, repository_root=root,
                                cache_root=args.cache)
    recovered = time.monotonic()
    require(state.artifact_identity == item.artifact_identity, "identity mismatch")
    hits = search(state.db_path, name, limit=1, mode="evidence")
    require(len(hits) == 1 and hits[0].declaration_id == name and hits[0].text,
            "exact search witness missing")
    result = json.loads(subprocess.check_output(
        [str(root/"tools/repo-search"), "context", "--db", str(state.db_path),
         "--name", name, "--depth", "1", "--token-budget", "4000"], timeout=120))
    require(result["target_id"] == name, "context target mismatch")
    require(any(e["source_id"] == name and e["target_id"] == neighbor
                for e in result["graph_edges"]), "expected dependency missing")
    evidence = {"source_id": item.source_id, "artifact_identity": state.artifact_identity,
                "catalog_sha256": accepted_catalog_sha256(catalog),
                "projection_fingerprint": state.projection_fingerprint,
                "hit": asdict(hits[0]), "context": result}
    digest = hashlib.sha256(json.dumps(evidence, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    receipt = {"status": "PASS", "phase": args.phase, "source_id": item.source_id,
               "artifact_identity": state.artifact_identity, "catalog_sha256": evidence["catalog_sha256"],
               "declaration": name, "neighbor": neighbor, "result_sha256": digest,
               "projection_bytes": state.db_path.stat().st_size,
               "recovery_ms": round((recovered-started)*1000),
               "total_ms": round((time.monotonic()-started)*1000),
               "peak_self_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
               "scope": "one selected local full projection, not full federation or live MCP"}
    args.out.write_text(json.dumps(receipt, sort_keys=True, indent=2)+"\n")
    print(json.dumps(receipt, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
