# Lossless native graph CSV values (#425)
Follow counterexamples in #425 comment7563687627 / research ec6c749.
Scope: canonical split CSV has non-null string fields; preserve empty strings
using read_csv force_not_null for VARCHAR columns only. Explicit per-row
non-null flag distinguishes actual SQL NULL from the CLI's literal NULL
rendering, while retaining original expanded ordered serving view comparison.
No compact transport, schema-policy expansion, graph publication change,
catalog changes, migration or cloud calls. The existing serving cache is
not invalidated or re-certified by this fix; old malformed graphs are not
claimed to be repaired automatically.

Five actual DuckDB1.5.5 tests: RED three false accepts and empty text
rejected; GREEN all five, including empty graph and Unicode, quoted text,
embedded newline. Existing seven local graph tests PASS. Dedicated native
prepared-split CI job explicitly runs new tests with its pinned CLI on PATH
so they do not silently skip for missing executable. Full dev/check and
Heavy Python run on candidate; exact-head hosted qualification required.

Offline accepted-artifact replay: current catalog pins checked against
independently verified cached split pairs, new split/graph from corresponding
full local SQLite using original preparation path; CREATED and REUSED,
exact complete split receipt equals pinned split. Fresh serving cache in
scratch verified publication and reuse. Six bounded forward/reverse queries
per corpus at depth2/max_edges30; each twice in managed NativeGraphSession,
compare full GraphResult to original SQLite via same traverse_connection.
All24 comparisons exact, Bignum703 edges and Fixpoint24998 edges.
No Turso/Neon calls; not a hosted service check, full remote recovery or
new performance claim. No source DB mutation; temporary dirs removed.
Reproduce: PYTHONPATH=src:. python3 research/graph-csv-values/replay.py OUTPUT
with matching local accepted full and split artifacts. See replay.json.
