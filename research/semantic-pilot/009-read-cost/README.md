# Pilot 009: live read cost and binding scan feasibility

Issue #303 / PR #306 / follow-up #307. Live measurement on exact head
f76fc4c3ffa23840e4050c99fa2f356e6a4aa509 (merged as 086d3aa7), same catalog
and final top5, local budget5 vs coverage budget20. One run each, 46/46,
zero writes. The counters come from successful Turso Hrana execute
responses; every statement supplied rows_read, rows_written and duration.
Reencoded JSON bytes are not measured wire bytes. Rows_read is not an
invoice or independently measured account quota debit. Timings are
uncontrolled. No further full federation runs needed for local diagnosis.

The reproduction script measure.py differs from the executed probe only
by taking the existing authorized workbench organization and platform URL
from environment rather than hardcoding them. Run only with explicit
read-budget consideration, on the pinned live revision, with the existing
governed Turso profile:

    PYTHONPATH=src:. python3 -B /path/to/009-read-cost/measure.py local-rank
    PYTHONPATH=src:. python3 -B /path/to/009-read-cost/measure.py coverage

No tokens, SQL response bodies, or source text are persisted. A complete
successful run requires all 46 corpora and all server counter fields.
The local binding SQL performs a separate name lookup for each non-null
candidate hint. EXPLAIN on eight cached accepted projections showed a
nodes scan (only the primary-key index). The local experiment verifies
all eight catalog-bound split receipts, uses four fixed query strings,
and compares all returned node rows per distinct hint (including
qualified-ID lookup when permitted). SQL IN placeholders generated only
from hint count; values bound. All 436 hint rosters agreed exactly.
27 batches replace 436 distinct-hint lookups. VM progress samples
(one per 100 SQLite instructions) 39999 -> 3922, a local proxy only;
not a measured Turso read reduction. This compares candidate-node row
sets, not the complete SearchHit binding algorithm or all ambiguity cases.

Reproduce from the research checkout with its verified local split cache:

    PYTHONPATH=src:. python3 -B research/semantic-pilot/009-read-cost/scan_comparison.py

Next #307: preserve exact/containing/ambiguous/fallback binding semantics
with bounded batches and complete SearchHit parity; test parameter
bounds and independently verify Turso read counters on a limited scope
before another full federation comparison. No projection migration.
