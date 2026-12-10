# FTS orphan/postings pass fusion — #278 / #425

Continuation of e3f8117 on the existing research branch. The current
production fingerprint does a separate orphan-posting scan before its
canonical sorted FTS postings scan. Test only that pair of operations,
not a new full verification path. Original docsize/orphan/schema and
receipt checks remain in production. No change to acceptance semantics.

First candidate: LEFT JOIN with explicit missing-rowid marker, four
unchanged canonical fields plus a temporary marker column; Python
generator strips marker, records minimum missing rowid and rejects at
end of stream. Correct even when legitimate sources.id is SQL NULL.
Second candidate (separately frozen after first mixed results): same
LEFT JOIN, SQL CASE calls a temporary sqlite3 UDF only for a missing
rowid; no fifth output column and no per-valid-row Python transformation.
Records same minimum orphan rowid, rejects after stream, unregisters
callback on success/failure. This callback is research only, no claim of
general registration/lifetime or malformed-database safety.

Six focused actual SQLite tests PASS: repeated terms, Unicode, nullable
source ID, empty index, two missing source rows with docsize rows removed,
same minimum orphan rowid rejection, callback unavailable after return.
Ruff PASS; both frozen source/protocol SHA manifests verified.
Existing accepted full Bignum, Fixpoint, Provenance Lean DBs; match full
logical digest against independent accepted split pin at preflight,
same canonical postings digest in every measured variant and original
file SHA unchanged. Stable local read-only connection; same pinned CPU.
Warmup then four paired samples for Bignum/Fixpoint and two for
Provenance in each panel. Includes both orphan/postings passes (baseline)
or combined pass, sort, canonical JSON row encoding and hash. Excludes
full preflight and file hashes; no peak RSS or end-to-end cold recovery.

| source | baseline first ms | fused first ms | baseline repeat ms | fused repeat ms | callback repeat ms |
|---|---:|---:|---:|---:|---:|
| Bignum |22.318|24.085|24.652|26.514|24.500|
| Fixpoint |152.146|163.671|154.162|164.856|165.107|
| Provenance Lean |2574.707|2278.096|2776.908|3019.265|2534.500|

Plans still use temp B-tree ORDER BY in all variants; original orphan
scan also DISTINCT. Avoiding one vocabulary traversal is not sufficient
to establish a net win. Fused version ~8% slower on smaller inputs in
both panels; on Provenance first ~11.5% faster, repeat ~8.7% slower.
Callback nearly tied on Bignum, ~7.1% slower on Fixpoint, ~8.7% faster
on Provenance in two samples only. No causal separation of SQL sorting,
cache or Python conversion cost. Not a universal speed claim.

Disposition: NOT_ADMITTED. Do not complicate integrity verification
or introduce a SQLite callback for mixed small-panel gains. Preserve
original orphan checks. Further optimization should be justified by
the actual dominant ordering/serialization cost and larger independently
pinned workloads, not by mechanically removing a scan. PR433 shared
full/search canonical stream optimization separately merged at
3d80b403aa8cdd298b448de5d5a3df654ea6201e. No live provider, catalog,
accepted-cache, deployment or Neon changes.

Reproduction from this research checkout (existing matching local
accepted full and split pairs): PYTHONPATH=src:. python3
research/fts-postings-pass/probe.py SOURCE BLOCKS OUTPUT, then same
arguments for callback_probe.py (2 blocks small, 1 Provenance).
PYTHONPATH=src:. python3 -m unittest discover -s
research/fts-postings-pass -p 'test_*.py'. Raw JSON and frozen protocols
retained. Current main has provenance helper changes, not a new
postings algorithm; this panel uses research checkout's pinned baseline.
