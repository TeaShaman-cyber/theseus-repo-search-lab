# Share canonical row encoding, retain both historical fingerprints

Refs #425 and #278 (cold recovery full FTS fingerprint cost). Research
branch ec6c749 based on 4c3e450; comparison with current main 832601e
showed unchanged _fingerprint_rows and split verification, provenance
helper refactored. Original _inspect calls _fingerprint_rows twice,
including repeated FTS context/orphan checks, ordered FTS postings scan,
docsize, nodes, sources and canonical JSON encoding. Candidate computes
two distinct SHA256 streams, routes edges and metadata to their respective
streams, feeds common sections to both in canonical key/row order. All
original schema, quick_check, orphan, file hash, parent and receipt checks
retained. Two hashes remain exact historical values. No digest reuse
across requests, new fingerprint format, or skipped acceptance gate.
Research copied _inspect and fingerprint function from pinned core for
isolated comparison; not production integration. Assumes stable verified
local inputs as before; no concurrent-modification qualification.

Six focused tests PASS, including equality of complete receipt and one
logical context invocation, independent distinct metadata/edge streams,
rehashed changed edge and FTS index, wrong parent, wrong search digest.
Initial RED missing candidate module, GREEN. Ruff research directory PASS.
No new dependencies. No remote release recovery or provider calls.

One warmup each mode; four randomized/reversed pairs on Bignum and
Fixpoint, two pairs on Provenance (bounded costly run, not statistical
generalization). Full verify_split_projection time, not just hash
microbenchmark; one CPU, warm existing local files, actual pinned split
inputs, complete receipt and pin equality on every run. Source file
hashes checked before/after. Source and protocol frozen before timing.

| Corpus | sources | edges | separate wall ms | shared wall ms | separate CPU ms | shared CPU ms |
|---|---:|---:|---:|---:|---:|---:|
| bignum-memory |499|703|71.660|49.859|71.618|49.848|
| fixing-the-fixpoint |1485|24998|621.329|429.718|619.438|427.245|
| provenance-lean |7102|60490|8879.917|4099.269|8869.709|4095.723|

All26 complete receipt comparisons match, including warmups. Every
timed pair faster. 30.4%,30.8%,53.8% median wall reduction respectively.
Provenance 2.17x observed speed ratio, two pairs only; raw samples
7569.661->3492.499 and10190.174->4706.040ms. No new RSS/disk peak
measurement; no extrapolation to Poincare's full cold 318s from #278.
No existing cache changes or new schema/pin. No production modification.
Disposition: candidate worth integrating as a shared canonical streaming
helper, not duplicating _inspect long term. Next test full existing split
verification negative suite and measure memory, snapshot semantics,
larger independently pinned corpora; preserve two hashes and exact
legacy single fingerprint for all other callers. Coordinate #278 rather
than repeat full artifact recovery; #401 PostgreSQL work untouched.

Reproduce from repository root with PYTHONPATH=src:.:
python3 -m unittest discover -s research/split-fingerprint -p test_pair.py
python3 research/split-fingerprint/benchmark.py SOURCE OUTPUT BLOCKS
(2 for Bignum/Fixpoint,1 for Provenance). Requires matching existing
accepted split dirs. SHA checks: sha256sum -c research/split-fingerprint/freeze.sha256.
