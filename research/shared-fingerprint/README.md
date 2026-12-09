# Shared canonical fingerprint streams (#425 / #278)

Integrates the research candidate 4b367af9e30557e11347b87ac5209bb7d2348137
into the existing production fingerprint implementation, not a second
copy of split inspection. Base main48a747340be3bf956ce8dadd56481c73862ce665.
Single fingerprint uses one direct SHA256 digest; split fingerprint pair
uses two distinct digests. Edges and metadata are written separately;
common canonical row sections are serialized once and fed to both.
The old key order, encoding, row batch size, logical digest values,
orphan/schema/quick_check checks, file hashes, receipt and pin remain.
The split inspection holds a single SQLite read transaction for a
consistent DB snapshot. No cross-request caching or changed catalog;
stable local files are still the input contract, no claim of safety
against arbitrary concurrent CSV/WAL mutations. Full single-fingerprint
callers retain the original value and direct hash updates.

Tests: RED observed context count2 instead of1; GREEN asserts one
context and equality to independently computed legacy search digest.
Wrong search receipt and rehashed corrupted FTS index rejected.
Existing negative suite retained. 25 focused tests PASS, full dev/check
1240 tests PASS, 6 SpecD specs and graph checks PASS; Heavy Python
Ruff and Mypy both scopes PASS. Initial lint/import and inferred union
typing issues corrected before final measurements.

Actual independently pinned cached split inputs. Fresh child Python
process per measurement, same interpreter and pinned logical CPU;
time includes full verify_split_projection, excludes child startup
and before/after independent file hashes. Peak RSS includes child startup,
not total host RSS or temporary disk. Baseline checkout3bba338 (relevant
projection.py and split_projection.py identical to base48a7473).
Candidate source and runner hashes frozen before successful timings.
Initial runner import through split_turso required scripts path; corrected
to directly import split_projection_sha256 before measurement.
One warmup each mode; four paired shuffled/reverse samples for Bignum
and Fixpoint, two for Provenance. Complete receipt and pin equality on
all26 executions incl warmup, file hashes unchanged.

| corpus | separate wall ms | shared wall ms | separate CPU ms | shared CPU ms | separate RSS KiB | shared RSS KiB |
|---|---:|---:|---:|---:|---:|---:|
| bignum-memory |86.202|50.054|85.202|49.981|24606|24768|
| fixing-the-fixpoint |594.649|506.770|594.163|506.358|27560|27364|
| provenance-lean |8438.455|4119.773|8435.880|4116.711|28726|28482|

Nine of ten timed pairs faster. One Fixpoint pair slower. Medians
descriptive only, especially two Provenance pairs; no universal speed
claim, meaningful RSS reduction claim or full cold Poincare extrapolation.
No provider calls, accepted-cache writes, Neon changes, installed CLI
or MCP deployment. Qualification concerns full local split verification,
not full cold recovery. Reproduce from candidate root:
PYTHONPATH=src:. python3 research/shared-fingerprint/measure.py SOURCE BASE_CHECKOUT OUTPUT BLOCKS
(2 for Bignum/Fixpoint,1 for Provenance). BASE_CHECKOUT is the exact
prior source revision above or its identical relevant base files.
sha256sum -c research/shared-fingerprint/freeze.sha256.
