# #278 / #425 — full fingerprint stage cost and publication boundary

Follow integrated split pair PR #433; this is separate diagnostic research
on the full SQLite recovery path, no change to acceptance checks. #278
comment7534817541 reports actual cold Poincare 318.107s with three full
fingerprints (build / private stage / final publication) totaling261.519s.
Current multicorpus.py _build_staged_cache uses build_projection, which
computes its logical fingerprint. _ensure_one independently verifies stage;
_publish_staged_cache verifies final or an independently published winner.
These are different boundaries, not simply redundant calls. Do not remove
the existing final verification or use a cached untrusted receipt as proof.

## Local diagnostic
Existing four accepted full SQLite files, matching independently pinned
local split receipts. No artifact download. Profile.py runs the original
single _fingerprint_rows implementation with a read-only connection,
timing boundaries between canonical JSON members, including query execution,
sort/iteration/encoding and digest updates. Context includes opening DB,
preparing initial cursors and FTS schema/orphan/provenance checks. Phase
time not a decomposition of SQLite sort vs Python encoding. One instrumented
logical sample per corpus, first logical CPU pinned. Full digest must equal
the accepted split's full logical pin; source DB byte hash unchanged.
Three separate warm physical file SHA and SQLite quick_check samples per
corpus, descriptive medians, not replacement-verification times. Peak
process RSS across diagnostic includes interpreter, connections and quick
checks, not a phase-specific or concurrent system peak. Existing baseline
checkout3bba33893d60f478c956bcd35139ebced37a166d, projection.py SHA
c84554473caf856c3ce6815c0d74950ac0556f6b4e353cf778f25d26981bdff8
(matches original single fingerprint behavior of main48a7473). Actual
raw measurements retained in per-source JSON files.

| corpus | bytes | full wall ms | FTS postings ms | physical SHA median ms | quick_check median ms |
|---|---:|---:|---:|---:|---:|
| bignum-memory |708608|35.925|23.557|0.684|2.023|
| fixing-the-fixpoint |12238848|290.230|144.281|8.367|12.947|
| mathlib-foundations |28426240|3960.852|3006.524|19.391|80.544|
| provenance-lean |40648704|4835.917|3726.022|26.865|60.272|

FTS postings account for76%/77% of observed full time on Mathlib/Provenance.
Physical hash much cheaper for these stable local files, but it does not
independently prove logical equivalence or validity. No cold/warm Poincare
run, no extrapolated speedup or claim of robust latency distribution.

## Concrete publication controls
Actual private Bignum copy. Compute exact logical pin, physical SHA and
device/inode, rename owning temporary directory; all remain equal after
rename. Ordinary committed DB mutation changes physical and logical SHA.
Separate disposable WAL-mode copy: disable auto checkpoint, checkpoint
before baseline, commit a node-name change while writer still holds WAL.
Main DB SHA unchanged, WAL nonempty, logical fingerprint changes. Thus a
physical main-file SHA alone cannot certify the state read by SQLite.
All three controls passed, original source bytes unchanged, temporary
directories removed. No acceptance gate changed. Research scripts and
original source hashes pinned; Ruff rule selection PASS.

## Candidate and constraints for #278
A future private staging handoff could carry a verified, request-local
physical identity of a fully checked, closed and journal-free projection
across a same-filesystem atomic publish. This is a hypothesis, not an
accepted implementation. Bind actual independently verified logical
fingerprint, complete receipt and all relevant artifact/descriptor/runner
inputs; check absence of live journals/sidecars, identity and bytes, and
exclusive stage ownership. Never transfer authority to an independent
concurrent winner, pre-existing or changed cache. Preserve independent
full verification on fallback, existing error and quarantine/rollback
semantics and no-overwrite publication. Need rigorous lifecycle and
negative tests (WAL/rollback journal, path substitution, concurrent winner,
mutation during check, mismatched receipt/provenance, failure cleanup) and
resource qualification. Prefer first optimizing intrinsic FTS scan/sort
without changing verification semantics where possible. Coordinate #278,
which owns recovery. No provider, catalog, installed CLI or Neon change.

Reproduce from repository root with baseline checkout on PYTHONPATH:
python3 research/full-fingerprint-cost/profile.py SOURCE
python3 research/full-fingerprint-cost/stage_control.py
Requires corresponding accepted local full/split artifacts. stdout only.
sha256sum -c research/full-fingerprint-cost/freeze.sha256
sha256sum -c research/full-fingerprint-cost/control-freeze.sha256
