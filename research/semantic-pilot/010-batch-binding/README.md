# Pilot 010 — bounded declaration binding batches (#307, PR #308)

Reproduces full SearchHit parity and scoped read-cost measurements.
Production candidate ce298b29, base 086d3aa7. Old live revision f76fc4c
is the reviewed parent of the base merge and has identical retrieval.
No schema or accepted-catalog migration. Eight verified split artifacts
and 352 old/new local cases (four lexical queries, absent, two exact IDs
per corpus; both modes; lexical limits 5, 20, 50, 101). Every field of
3298 hits matched, including 32 exact and 1255 unbound hits, 172 empty
cases. SQLite trace counts include internal statements, not HTTP calls.

From the candidate checkout, obtain the exact old source in disposable
scratch using Git; the script checks its SHA256 before loading it:

    git show 086d3aa7e2f03c35874ff60660242a9f60549356:src/theseus_repo_search/retrieval.py > /tmp/rs307-old-retrieval.py
    PYTHONPATH=src:. python3 -B /path/to/010-batch-binding/parity.py /tmp/rs307-old-retrieval.py

The durable parity script differs from the observed probe only in
explicit old-source path and pre-load digest verification.

Live measurement: run measure.py in each exact old/candidate checkout,
with existing authorized workbench environment. Fixed three source/query
pairs, 20 hits each; all successful SQL responses report rows_read and
rows_written. Canonical full MultiCorpusResult hashes identical per pair,
including local rank, IDs, text, provenance and score. SQL statements
87 -> 30, server-reported rows_read 41640 -> 11221, zero rows_written.
One timing sample per pair; not controlled latency, billed debit or
whole-federation claim. No source text, tokens or response bodies retained.

    PYTHONPATH=src:. python3 -B /path/to/010-batch-binding/measure.py

Run live comparison only with appropriate existing read budget.

## Full catalog follow-up

After scoped savings were established, one full coverage query was
repeated on ce298b29: Monotone LipschitzWith, final limit5, per-corpus
budget20, all 46 available. Server rows_read862438, SQL456, rows_written0.
Compare the historical 009 receipt (coverage rows_read5808110, SQL1060,
local-rank rows_read1972745, SQL605). Reduction vs coverage 85.15%,
vs historical ordinary mode 56.28%. Not a fresh paired latency or
account-billing measurement. All five serialized hit objects exactly
equal the saved earlier live coverage CLI output; SHA256
7a924baebf162196adae28ac19555f3490687bb1ee9156a01ed1a5acc4725f97.
The old hit receipt came from the initial coverage implementation;
the later Unicode correction does not change this ASCII-query witness.
No raw response bodies persisted. Reproduce the full replay using the
earlier saved CLI JSON as the argument:

    PYTHONPATH=src:. python3 -B /path/to/010-batch-binding/full-replay.py /path/to/old-coverage.json

Fresh reconstruction of the old response requires the pinned old
checkout and another live query; do not repeat it solely for this receipt.
