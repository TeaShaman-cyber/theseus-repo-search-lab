# #425 — actual accepted split graph verification transport

Base main 4c3e4509970248f9024f1bc8994298bbdd950a6d, DuckDB1.5.5.
#401 already uses native PostgreSQL COPY, so this independent study
does not modify PostgreSQL ingestion, migration, credentials, or deployment.
Three existing independent local split directories matched the current
accepted catalog split pin and were reverified with verify_split_projection
before each benchmark series. No new corpus downloads or source DB writes.

## Experiment
Baseline is the actual _verify_graph: native ordered nodes and expanded
serving view in two processes, exact Python CSV comparison. Combined
uses one native process and one ordered output file. Compact additionally
LEFT JOINs the actual serving view to the already-verified dictionary,
returning numeric keys rather than repeating declaration names. It compares
every resulting row including relation, evidence grade and producer, not
counts alone. Existing native limits512MB/threads2, one logical CPU,
read-only original graph. Four randomized/reverse rounds per corpus per
series; one warmup per mode. Both series on the same three pinned corpora;
the second follows non-semantic lint cleanup, not independent workload
generalization. Separate resource measurements on provenance-lean three
fresh processes per route (blocked order, not paired). resource.getrusage
RUSAGE_SELF/RUSAGE_CHILDREN replaces the proposed GNU time invocation:
individual process peaks, not concurrent total RSS; CPU includes Python
startup and descendants. Independent split preflight outside resource
child. Temporary output byte counts are logical file sizes, not peak disk.
Raw samples and pins in JSON; original pre-lint source stored as text
under pilot-source, original hashes in pilot-*sha256; current hashes
verify via sha256sum -c from repo root. Original protocol bytes are
retained as base64 (one trailing space removed from current protocol
after measurement); both series used the same substantive procedure.

| corpus | edges | pilot baseline/combined/compact ms | rerun baseline/combined/compact ms | expanded/compact output bytes |
|---|---:|---|---|---|
| bignum-memory |703|71.349 /31.591 /43.904|70.537 /43.976 /37.604|142812 /98409|
| fixing-the-fixpoint |24998|219.316 /201.814 /147.276|202.528 /139.814 /180.067|4583627 /3024914|
| provenance-lean |60490|463.175 /512.920 /297.464|324.716 /378.400 /277.726|11622944 /8344225|

Compact median improvement over baseline on all three in both series,
but mixed comparison with combined and noisy wall samples. Provenance
reduction 35.8% pilot, 14.5% rerun; output 28.2% smaller in both.
Resource rerun medians on provenance (individual max RSS KiB):
baseline Python34324/child66032, combined34324/67280, compact34324/61416.
Total CPU medians826.843/517.841/434.807ms; unpaired resource samples,
not universal latency or system RSS proof.

## Correctness
Eight independent scratch-copy mutations: missing edge, duplicate/extra
edge, changed grade, incorrect view, dangling endpoint, changed node,
unknown view endpoint, extra node. All 24 method/control comparisons
reject in each of two runs. Original files only opened read-only; no
retained scratch copies. Exact ordered serving row comparison retained.
Ruff with heavy-python rule selection passed after splitting assertion,
binding callbacks and dict literal cleanup; measurements repeated.
No production files changed. No claim of full cold recovery, comprehensive
schema equivalence, concurrent publication or larger CLRS/Navier behavior.
Candidate relies on verified unique canonical node dictionary and typed
serving view; CSV null/empty distinction and unusual Unicode ordering,
schema corruption, hidden compact rows outside the serving view, native
timeout and publication controls still require targeted coverage before
adoption. Original verifier remains authoritative. No general performance
claim based on three selected corpora. Next: independently verify larger
accepted split inputs when available; test complete cold prepare and
resource bounds, including the existing publication/error contracts.
Coordinate #278; do not duplicate #401.
