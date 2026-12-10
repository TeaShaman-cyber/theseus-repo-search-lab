# Local cold projection lifecycle — #278 / #425

Current pinned main 7abd3ea846b51adf5f7ba233f90a2e6bd8ee97ca.
Follow rejected FTS micro-optimizations (219f91a). Inspect actual
multicorpus._ensure_one / _build_staged_cache / _publish_staged_cache,
projection.build_projection and scripts.consume_accepted_release.
A complete cold path calls load_artifact at release verification,
projection construction, stage verification and final verification.
It computes the full logical projection fingerprint at build, stage,
and final (or winner). These are distinct integrity boundaries.

## Actual local lifecycle replay
Four existing full accepted corpus artifacts with matching independent
split pins. Source DB and receipt identities checked against catalog row
and independent split receipt. New private temp directory with a copy
of already extracted artifact and original legacy cache receipt.
Current exact main source snapshot, actual build_projection,
post-build quick_check and _verify_cached_state with legacy=True,
same corpus, current descriptor/runner and original legacy catalog key.
Rebuild must match the independent full logical pin. Rename private
stage to new private final, then repeat actual full verifier. This is
a measured local replay of the successful uncontested publication
path, NOT a new catalog namespace admission, not a call to the actual
_publish_staged_cache (no lock/repair/winner branch), not full remote
cold recovery. No downloaded release, extraction/acceptance costs,
source rehydration, or online operation included. Existing full cache
not read as current v2 authority. Actual existing receipt unchanged.

Instrument nested load_artifact, projection_fingerprint and quick_check
calls with monotonic wall/CPU clocks, preserving all work. Same one
logical CPU; one sample per corpus, two for Provenance. Phase highwater
RSS is cumulative process peak, not stage-local memory allocation.
Time sum excludes copying the already extracted artifact, additional
physical diagnostics and cleanup. Parent process and remote costs not
included. No simultaneous peak or general latency claim.

| source | local total ms | build ms | stage verify ms | final verify ms | three artifact loads ms | three fingerprints ms |
|---|---:|---:|---:|---:|---:|---:|
| Bignum |226.403|109.783|59.658|55.045|63.964|104.946|
| Fixpoint |2401.103|884.230|719.798|784.415|1273.903|901.981|
| Mathlib Foundations |19171.545|7778.895|5769.050|5523.426|2472.538|15218.007|
| Provenance Lean |15117.861|5332.434|5041.045|4679.005|4384.740|9594.986|
| Provenance repeat |17713.813|5503.143|6015.011|6103.808|5050.613|11700.679|

The cost of final verification is 24.3–34.5% of this observed local
path. This is a cost component, NOT an achieved saving. In Fixpoint
artifact validation alone exceeds total logical fingerprint cost.
All five actual rebuilds and both subsequent full checks agree with
the accepted independent logical pin. Three actual artifact loads
per replay (initial release extraction not run). 32 existing
multicorpus/projection tests PASS on exact current main; Ruff PASS on
research files. Source DB byte SHA unchanged; temporary copies removed.

## Diagnostic of same-file handoff (not a replacement verifier)
Before and after uncontested rename measure device/inode/size/SHA256
for DB, receipt and every regular nonsymlink artifact member.
Confirm journal_mode=delete and absence of WAL/SHM/journal sidecars
in private stable scratch directories. All compared fields identical
across rename; all original full verifications still performed.
Combined before/after diagnostic times: Bignum4.641ms,
Fixpoint36.916ms, Mathlib78.949ms, Provenance133.990/118.806ms.
Not an equivalent verifier, no trust in diagnostic alone, no new
receipt format or production cache promotion.

Actual Bignum scratch controls: same-tree rename preserves full
verified fingerprint; current producer descriptor byte change rejected
by existing verifier despite unchanged cache tree; artifact nodes member
change rejected despite identical DB SHA; independent same-byte copy
has different inode and requires normal full verification; ordinary
committed DB change rejected by existing full fingerprint check.
All pass. Prior e3f8117 WAL control still relevant: main-file bytes alone
do not represent logical DB state. No concurrent mutation, crash,
permission or TOCTOU proof in this experiment.

## Disposition / next bounded question
The architecture-level cost is real, not only serialization. A candidate
should consolidate verification inside a private owned staging lifecycle,
preserve independent verification of published state and existing/winner
fallback and rollback semantics, and explicitly bind the current producer
inputs and all verified artifact/DB evidence. No automatic acceptance
based on file hashes or a remembered receipt. The measured physical
diagnostic is an upper-bound opportunity indicator only. Do not remove
a verification boundary or change acceptance authority on this evidence.
Coordinate #278; test actual recovery/repair/winner behavior on fixture
and pinned local artifact before any promotion. No locally cached full
Poincare index found by bounded path search; no large download given
current disk usage92%. No Poincare speed inference or full remote test.
No production, Neon, provider, installed CLI or catalog changes.

Reproduce by extracting exact main from base.txt (src scripts producer
tests) into a private directory; cwd that source snapshot, PYTHONPATH=src:.
run this probe.py SOURCE OUTPUT and control.py. Requires existing
matching local legacy full and independently accepted split pairs.
Source scripts hash recorded after measurements; no claim of prospective
freeze. Raw phase/call receipts retained. No full dev/check for this
research-only change.
