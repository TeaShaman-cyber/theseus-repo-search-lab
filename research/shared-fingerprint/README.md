# #425/#278 — shared canonical stream, unchanged fingerprints

Integration of research 4b367af (see #425 comment7564756191).
Base main 48a747340be3bf956ce8dadd56481c73862ce665. Existing
`_fingerprint_rows` remains the single-digest entry point; both single
and paired modes use the same canonical encoder and ordering in
`_fingerprint_streams`. For split inspection, only the edge and metadata
sections differ; feed the common sections once to independent SHA256
states. Both logical fingerprints and split pin remain exactly the
historical values. Keep all schema, orphan, quick_check, file integrity,
parent fingerprint and receipt checks. Explicit SQLite read transaction
covers inspection and both digests. This is not a filesystem-wide atomic
snapshot or an extension of the existing immutable split-input contract.
No cross-request reuse, no schema, accepted catalog, provider or migration
change. Does not remove repeated full recovery checks in #278.

## Measured integration candidate

Recovered existing uncommitted worktree and measured receipts; checked
all source/runner hashes in freeze.sha256 before qualification. Baseline
checkout 3bba33893d60f478c956bcd35139ebced37a166d contains the same
pre-change fingerprint logic as main. Fresh subprocess per measurement,
fixed logical CPU, one warmup per mode, randomized/reversed paired
orders (4 pairs for Bignum/Fixpoint, 2 Provenance), existing independently
pinned local split files. Includes full verify_split_projection, not
just hashing. Wall/CPU exclude process startup; peak RSS includes it.
Whole complete receipt and catalog pin equal on all 26 runs including
warmups, source file hashes unchanged. Raw samples retained.

| Corpus | Separate wall ms | Shared wall ms | Separate CPU ms | Shared CPU ms | Separate/shared peak RSS KiB (median) |
|---|---:|---:|---:|---:|---|
| Bignum |86.202|50.054|85.202|49.981|24606 /24768|
| Fixing the Fixpoint |594.649|506.770|594.163|506.358|27560 /27364|
| Provenance Lean |8438.455|4119.773|8435.880|4116.711|28726 /28482|

Provenance 51.2% lower wall median; nine of ten timed pairs faster
(Fixpoint one slower). No meaningful observed peak RSS change, no peak
temporary disk measurement, no independent workload generalization or
Poincare full recovery claim. Same three corpora as exploratory research.
No remote download or database mutation.

## Qualification

New regression test explicitly reproduced RED (2 logical contexts versus
1) with baseline checkout, GREEN on candidate. Existing full/split
fingerprint tests plus new wrong search digest and rehashed FTS-index
controls: 25 tests PASS. Full dev/check 1240 tests PASS, six SpecD specs
and graph checks PASS; Heavy Python PASS (both Ruff/Mypy stages).
No weakened test/coverage gate. Hosted exact-head checks required.
Reproduce from repository root with PYTHONPATH=src:.:
python3 research/shared-fingerprint/measure.py SOURCE BASE_CHECKOUT OUTPUT BLOCKS
(2 for Bignum/Fixpoint, 1 for Provenance). Requires matching local
accepted split cache and clean baseline checkout at exact revision above.
Run sha256sum -c research/shared-fingerprint/freeze.sha256.

## Worker input boundary correction
SonarCloud flagged the old measurement child's raw filesystem-path argument
on exact head 88d8e0c. The algorithm itself and all earlier measured
fingerprint results are unchanged. The worker now accepts a source ID only;
it resolves the catalog entry with its accepted split pin, requires a unique
matching local receipt and rejects receipt paths outside the canonical split
cache. Baseline and candidate resolve independently from their own checkout.
Stable trusted local cache is still the contract; no claim about concurrent
hostile filesystem mutations. No scan of arbitrary user-provided DB paths.
The raw-path test failed before correction, passes after; symlink escape
control passes. Both are offline temporary-directory tests. On corrected
worker Bignum two paired timings plus warmups all six receipts exactly match:
median full verification 65.258 -> 40.257 ms; raw worker-bignum.json.
No new performance claim beyond the original panel. Original freeze.sha256
describes exact original measured code (bfd57ec); the original runner is
available via git show bfd57ec:research/shared-fingerprint/measure.py.
worker-freeze.sha256 pins the corrected worker and tests, core files remain
unchanged. This is a research runner input correction, not a QA exemption.
