# Bounded structural discovery orchestration (#265)

Research-only pilot, not installed CLI or MCP serving. The caller specifies
a text query and discovery/evidence intent, not the backend. Run from an
exact checkout under the existing governed query profile:

```sh
python3 research/discovery-orchestration/discovery_orchestration.py lcs_correct --source clrs-lean --context-limit 1
python3 research/discovery-orchestration/discovery_orchestration.py 'edit distance' --mode evidence --context-limit 1
PYTHONPATH=src python3 -m unittest discover -s tests -p test_discovery_orchestration_research.py
python3 research/discovery-orchestration/verify_trace.py
```

One agent-facing invocation runs the existing bounded graph-search (Turso +
Kusto), then at most two context operations for distinct exact graph bindings
in lexical rank order (split entries: Turso + local DuckDB). Preserve initial
payload, exact source/artifact/catalog/revision/target identity, individual
statuses and omitted exact roots. Failure or missing graph binding cannot
become a successful complete research result. A lexical miss does not become
a graph call. No automatic alternate search mode, retry, corpus promotion,
new credential or service. Context is independent evidence, not a fallback
claim that restores missing Kusto coverage. It can still be useful when
reachability is degraded.

The existing helper's ER-03 advisory-only contract is unchanged. This pilot
is a separate executor over the already bounded read-only interface.
Symbolic path ranking requires an explicit research target and candidate
set; don't automatically invent either, or execute every operation on every
query. Query-time producer, MotherDuck and release authority remain unchanged.

## Independent QA

Inspired by Brain CLI #37/#38/#39/#42: finite Python outcome reference model
(96 combinations plus focused scenarios); independent DuckDB relational
constraints on 288 execution traces. Five intentionally corrupted trace
controls must be rejected. SQL runs on synthetic data in memory, not against
a new cloud resource. This is a finite abstraction, not whole-program proof
or CodeQL/Gobra certification. No new query-time dependency.

## Observations

See 265-live-receipts.json, base 39bf32c. The first three observations used
the pilot with implicit default discovery mode; the last used the added
explicit evidence mode. Both positive controls retained the full direct
graph-search and context payloads (canonical JSON equality). One vs two
agent-facing invocations; still two underlying calls. The envelope costs
367 additional bytes in each positive case. No token, latency, relevance
or universal improvement claim. CLRS context exhausted 1000-token budget
(four omitted chunks), Zeta23 complete. A broad edit-distance search found
related lexical candidates, not a verified Levenshtein result; strict
evidence mode found zero seeds over all 42 available corpora. Neither
establishes mathematical absence outside the indexed query scope.

For manual independent replay use the same graph-search arguments printed
in the pilot source, and for each selected exact hit run:
`repo-search query context SOURCE ROOT --depth 1 --max-edges 30 --token-budget 1000`.
Compare parsed JSON (not timestamps or process runtime) and the canonical
UTF-8 sorted-key compact JSON SHA-256. No source text persisted here.

Next adoption gate: evaluate a held-out agent task with the real interface
against the strongest existing direct route; decide whether this orchestration
belongs in the existing query CLI. If so, specify integration and bounded
context choice in the native SpecD lifecycle before protected helper changes.
No MCP deployment or automatic symbolic reasoning in this pilot.

Native successor: `repo-search query discover` (see the discovery spec). The
independent relational oracle can also evaluate the native composer:

```sh
PYTHONPATH=src python3 research/discovery-orchestration/verify_trace.py --native
```
