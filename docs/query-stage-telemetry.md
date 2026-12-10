# Query stage timing observations (#162)

The default CLI behavior and JSON results are unchanged. A trusted local
operator can explicitly enable sanitized stage observations with
`REPO_SEARCH_STAGE_EVENTS=1`. The process writes one bounded
`REPO_SEARCH_STAGE_V1 <JSON>` line to stderr per completed measured call.
These records are not output to stdout or automatically exported.

Each record has a fixed stage name, start_unix_ns, monotonic duration_ns,
and outcome OK/ERROR. There are no query strings, SQL/KQL, credentials,
paths, result rows or exception messages. Timing is measured in the client,
not on the server. In particular:

| Stage | Measured boundary |
|---|---|
| turso.connect | Corpus lookup, short-lived read-only token and identity checks |
| turso.query | Actual read connection call, including response decoding |
| kusto.connect | Client initialization and governed token acquisition |
| kusto.query | ADX request and response decoding |
| graph.cache | Verified graph cache lookup or recovery |
| duckdb.query | Actual local native graph execution |

Turso connect includes some Turso query calls; concurrent calls may overlap.
Sums are not end-to-end wall time or independent stages. OK is execution
success, not relevance or completeness. The normal retrieval status and
coverage remain authoritative for retrieval. A no-hit result is not an
exception. No stage is fabricated for a skipped backend.

A process emits at most 512 observations and one explicit truncated sentinel.
The output lock prevents interleaved records during threaded fanout. Failure
of the diagnostic sink does not change search semantics. An absent observation
does not establish that a backend was never invoked (e.g. killed process or
sink failure); consumers must expose incomplete telemetry explicitly.

Example on the authorized workbench with its existing connection profile:

```sh
REPO_SEARCH_STAGE_EVENTS=1 ./tools/repo-search query discover cost_triangle --source openai-edit-distance --context-limit 1
```

This opt-in stderr protocol is an internal local instrumentation bridge, not
a network API. The local MCP gateway validates the fixed schema, bounds and execution
time window and constructs backend child spans with measured start/end times
under its CLI span. Its local summary stores counts, errors and duration sums
plus OBSERVED/PARTIAL/NOT_OBSERVED/NOT_REQUESTED status. Neither the raw
diagnostic text nor query arguments are included. A global 46-corpus search
produced 462 observed backend calls in one live canary; exporting every call
remotely requires an explicit volume/retention policy. The existing CLI
credentials, catalog and retrieval algorithms remain unchanged.

For the explicitly selected PostgreSQL workbench profile, the same private
local stage protocol accepts postgres.resolve (fixed reader resolution),
postgres.connect, postgres.inventory, postgres.identity and postgres.query.
The bounded lexical capture status and retry count survive the local gateway
summary; no query or credential is exported. As with other local stages,
this is not delivery to cloud Tempo, nor a hard wall-clock guarantee.
