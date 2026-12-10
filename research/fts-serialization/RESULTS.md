# FTS canonical encoding and ordering cost — #278 / #425

Follow 95b32a4 (rejected orphan/posting scan fusion). Do not remove
orphan checks or change canonical ordering. Test only serialization and
query costs; no production implementation or infrastructure changes.

## Posting-section panel
Existing independently pinned full/split pairs. Baseline research
95b32a4; current main uses same posting query/batch256 canonical encoder.
Same read-only SQLite connection, one logical CPU. Full logical pin
preflight, exact posting digest on all encoding modes, original file
SHA unchanged. Ordered/unordered cursor drains check counts only;
never use drains as integrity verification. One warmup per mode,
four random/reverse paired samples for Bignum and Fixpoint, two for
Provenance. Timings are descriptive; differences between drains and
hashing include different row/SQL work and are not additive attribution.

| source | postings | batch256 ms | batch1024 ms | batch4096 ms | native JSON ms | ordered drain ms | unordered drain ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| Bignum |15537|22.674|22.973|22.745|20.017|14.439|13.048|
| Fixpoint |89488|154.212|155.940|168.483|120.962|95.923|74.375|
| Provenance Lean |1089013|2505.302|2285.511|2551.443|2061.217|1758.648|1325.075|

Native json_array produces one encoded four-field array per row; Python
joins at most256 rows and updates the original SHA stream. No group
aggregation, no entire postings list in memory, no new dependency.
Batch1024/4096 alone show no consistent gain. Native reduces observed
posting section medians11.7%,21.6%,17.7%. Ordered drain is materially
more expensive than unordered on larger corpus; no causal isolation
of sorter vs join, row decoding or cache effects.

Three explicit byte/digest equality tests, 44 scalar rows incl Unicode
composed/decomposed, emoji, control chars, literal NULL, SQL NULL,
integer max, empty, batch boundaries. Both actual Python3.12.3 /
SQLite3.45.1 and Python3.11.18 / SQLite3.53.1 pass all3. SQLite JSON
functions built-in by default since3.38 (https://www.sqlite.org/json1.html),
but optional builds and future serialization changes remain a portability
concern. Sampled equality is not a proof of canonical byte equivalence
on all SQLite builds/types. Preserve the Python authority unless evidence
justifies an implementation change.

## Full candidate experiment
Separate scratch source snapshots of current main4fbd6317bda6b5c84896efaa9fb877974eb4d5a8.
Only _fingerprint_streams posting section changed in native snapshot;
all other source and all integrity checks identical. Exact patch retained
as full-candidate.diff.b64, source revision full-base.txt. Not committed
to production. 25 existing focused projection/split tests PASS on each
of the two installed Python/SQLite pairs; no full dev/check for this
research-only scratch patch. Initial lint assertion split corrected
before freezing and timing; Ruff PASS on measured research sources.

Full phase computes actual full fingerprint on read-only connection.
Split phase actual verify_split_projection, both historical hashes and
complete receipt compared to independently accepted pin. Fresh child
process each execution, same CPU, two pairs per panel plus two warmups.
Time includes real verification but not child startup, pre/post physical
file checks or catalog loading; RSS includes process startup/preflight,
not system simultaneous peak. All36 executions (6 panels x6) exact
accepted result/receipt checks PASS; full and split file SHA unchanged.

| source/phase | Python | baseline ms | native ms | baseline RSS KiB | native RSS KiB |
|---|---|---:|---:|---:|---:|
| Fixpoint full |3.12|312.129|242.774|31994|31956|
| Fixpoint split |3.12|341.074|278.250|32432|32514|
| Provenance full |3.12|2957.187|2709.160|32322|32228|
| Provenance split |3.12|3289.507|3364.226|33342|33410|
| Provenance split repeat |3.12|3388.103|3498.641|33396|33240|
| Fixpoint split |3.11|327.680|305.217|33964|33702|

Provenance full improves8.4% but split slightly slower in both panels.
Fixpoint full/split improvements observed, no meaningful peak RSS
difference. No full cold artifact recovery, no Poincare extrapolation.
No claim of statistical significance from two pairs per panel.

Disposition NOT_ADMITTED: posting-only speedup does not consistently
translate to complete verification; do not introduce new dependency on
SQLite's exact JSON encoding contract for this mixed benefit. Keep
original batch256 Python encoder. No production, catalog, accepted cache,
Neon, deployed CLI or MCP changes. Avoid further micro-optimization
without a larger justified workload. Revisit #278's actual full recovery
cost with its owner; this panel does not decide the staging handoff.

Reproduction: research checkout with existing matching local artifacts,
PYTHONPATH=src:. python3 research/fts-serialization/probe.py SOURCE BLOCKS OUTPUT
(2 blocks smaller,1 Provenance). Same test discovery as original protocol.
For full comparison extract git archive of full-base.txt src,
producer/accepted-corpora.json,tests to two scratch roots, apply decoded
patch to native/src/theseus_repo_search/projection.py; run full_probe.py
SOURCE full|split BASE_ROOT NATIVE_ROOT OUTPUT with chosen interpreter.
All three freeze manifests and raw JSON retained. Disposable snapshots
removed after saving results.
