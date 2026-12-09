# Exact transport and graph preparation — #425

Continuation c4d6810, pinned base main4c3e450, DuckDB1.5.5.
No change to the main implementation, PostgreSQL migration, cloud resources,
accepted catalog or accepted cache files. All test graph mutations in private
disposable directories. Original verification transport is not yet a safe
general-purpose equivalence checker.

## New counterexamples and correction

Actual DuckDB fixtures demonstrate:
1. Previous compact JOIN can match an uppercased source under NOCASE;
   original expanded verifier rejects this, old compact accepts. New
   compact uses encode() byte equality and binary order, rejects it.
2. Both original and previous compact accept SQL NULL producer instead of
   literal text "NULL" because CLI CSV renders NULL as that string.
   New variants add explicit nonnull flags and reject it.
3. Hidden dangling compact edge omitted by serving view is accepted by both
   original and previous compact. New variants check compact row count.
   A same-count hidden row replacement with a separately preserved view
   still passes strict_view; strict_full rejects by exact compact row readback.
4. Current CSV builder interprets empty producer as NULL; both original
   and strict reject the resulting graph compared with the expected empty
   string. Setting the actual cell to empty text in the disposable fixture
   makes both accept. This is a separate import correctness gap, not fixed
   by the research verifier. No evidence that it affects an accepted corpus.

New variants check exact ordered column names/types, node dictionary and
actual serving view rows with explicit nonnull flags and byte-exact endpoint
matching. strict_full also independently reads every compact row. Neither
claims arbitrary view definition, table kind, collation, constraint, or
future query semantics equivalence; the counterexamples are specific
observable data checks, not a threat model for untrusted executable DBs.
Valid Unicode incl composed/decomposed strings, embedded commas/quotes/newlines
and literal NULL passed. Six focused actual native tests RED missing module,
GREEN. Four additional tests: injected verifier timeout leaves no final or
staging graph, valid/invalid simulated atomic-link race winner with actual
native verifier, empty CSV boundary. Race and timeout are controlled fault
injection, not actual concurrent stress or wall-clock native timeout.
10 research tests PASS, existing7 local_graph_cache tests PASS, repository
dev/check1222 tests PASS, 6 SpecD specs and graph validation PASS, Ruff
heavy-python rule selection on research directory PASS. No core source edited.

## Real graph preparation
Existing independently pinned split directories copied without graph into
fresh scratch. Original prepare_local_graph/build, local verifier injection
only. All CREATED then REUSED with exact accepted receipt and independent
post-check by original and strict_full. Four random/reverse paired rounds
after warmup for Bignum and Fixpoint; copy, additional post-check, cleanup
outside timing. Includes split verification and graph preparation/publication
or reuse. One additional full SQLite->split->graph scratch rebuild per
corpus from locally existing full projection, not network recovery; both
physical split receipt and accepted pin match exactly.

| corpus | mode | cold graph prep ms | warm graph prep ms | cold verify ms | warm verify ms |
|---|---|---:|---:|---:|---:|
| bignum-memory |baseline|229.995|168.194|69.704|67.598|
| |strict_view|275.368|162.611|50.955|53.505|
| |strict_full|363.357|214.426|97.876|83.789|
| fixing-the-fixpoint |baseline|988.863|848.377|214.787|194.753|
| |strict_view|1070.700|789.445|176.892|150.753|
| |strict_full|1337.784|1080.608|353.304|347.983|

Full rebuild wall Bignum298.736ms, Fixpoint1825.238ms, both accepted pins
exactly equal. Strict view saves verifier time, does not improve observed
median cold graph prep in these two corpora. Full is more expensive.

Combined benchmark call timed out after Fixpoint receipt was written.
Provenance original run had no complete receipt; no process remained,
exact leftover scratch directory removed and absence checked. Separate
bounded runner prepare_parts completed only one warmup per mode on
Provenance (retained provenance-parts/warmup.json). Cold prep
9004.501/9078.929/10070.033ms, warm8338.200/14051.246/8357.683ms for
baseline/view/full. Warm verify402.522/507.468/615.653ms. Non-verifier
work (largely existing independent split verification in warm path)
dominates this observation. Not a paired timing distribution. Full
Provenance preparation repetitions and full SQLite rebuild NOT_RUN as
a complete qualified experiment. Instead froze and ran separate isolated
verifier timing after independent split preflight: four random/reverse
paired samples, same 60490 edges, no graph change:
baseline593.026ms, strict_view399.307ms, strict_full696.846ms.
View33% faster median; full17.5% slower; strict_full stronger than baseline.
Strict output8674561 /17128873 bytes; old baseline output11622944 bytes
measured in previous series, not remeasured in isolated run.
No new RSS measurement or large CLRS/Navier independent split available.
No general latency claim. No source download or accepted cache mutation.

## Disposition
Do not promote old compact verifier: specific counterexample. Strict view
is a candidate for exact serving values with schema/count checks, not
complete underlying storage parity. Strict_full is stronger but does not
win overall on measured workload. Prioritize a narrow fix for lossless
CSV handling (explicit NULL distinction, correct empty-string import),
with existing acceptance/publication gates; separately decide full
storage parity contract and optimize dominant independent split
verification with #278. Do not silently drop integrity checks or repeat
whole large recovery for a minor transport change. #401 unchanged.

Reproduce from repository root with PYTHONPATH=src:. and native DuckDB:
python3 -m unittest discover -s research/graph-verification -p 'test_*.py'
(the lifecycle tests require existing accepted Bignum split);
python3 research/graph-verification/prepare_benchmark.py SOURCE OUTPUT
for Bignum/Fixpoint; prepare_parts.py provenance-lean warmup DIRECTORY
for the recorded warmup; strict_verify_benchmark.py provenance-lean OUTPUT.
The runners verify accepted split pins and use scratch copies.
Hashes: strict-freeze.sha256, boundaries.sha256, parts-freeze.sha256,
strict-verify-freeze.sha256. Current raw JSON receipts retained.
