# Lexical transport diagnostics (#162)

A partial search must distinguish an unavailable corpus from a corpus with
zero matching declarations. An HTTP failure code alone does not distinguish
a timeout, a connection error, or a status response. Preserve the existing
retrieval status, coverage, ordering and error codes; add observations, not
a retry or fallback policy.

```mermaid
flowchart TD
    A["Bounded lexical worker"] --> H["Shared JSON/HTTP boundary"]
    H -->|Valid response| S["Existing retrieval semantics"]
    H -->|HTTP or I/O failure| C["Finite class; HTTP status if observed"]
    C --> U["Unavailable corpus; worker elapsed_ms"]
    S --> F["Ordered federation result"]
    U --> F
    F --> J["Private request journal: validated fields only"]
    J --> T["Exact request_ref / trace_id readback"]
```

| Observed class | Meaning |
| --- | --- |
| HTTP_AUTH | HTTP 401 or 403, not proof of expired credential |
| HTTP_RATE_LIMIT | HTTP 429, not attribution to a specific upstream quota |
| HTTP_SERVER | HTTP 500–599 |
| HTTP_OTHER | Other unsuccessful HTTP status |
| TIMEOUT | TimeoutError, including a URL error wrapping it |
| DNS | socket.gaierror |
| TLS | ssl.SSLError |
| HTTP_DISCONNECTED | http.client.RemoteDisconnected |
| CONNECTION_REFUSED / CONNECTION_RESET | Corresponding connection error type |
| HTTP_PROTOCOL | Other HTTPException |
| OTHER_IO | Other I/O error; cause not further established |

Classification uses exception types or numeric HTTP status only, not error
messages, response bodies, hostnames, tokens, SQL, query or source text.
An HTTP status is observed at the client boundary; it does not identify which
upstream component produced the error. Invalid JSON, projection identity
mismatch and source coverage keep their existing separate codes.

Optional `transport_class`, `http_status`, `elapsed_ms` accompany
`source_id`, `code` in a failed lexical corpus. `elapsed_ms` is monotonic
wall time from worker entry until the error is caught, not just HTTP latency,
and excludes waiting for a worker slot. Success timings and nontransport
failure timings are not part of this slice. No absent timing is imputed.
The private request journal validates the finite class/status pairing and
numeric bounds, omits malformed metadata, and does not persist the message.
Existing rows without optional fields remain valid. The compact OTLP export
is unchanged; exact-ref journal readback is the diagnostic route for now.

The wrapper can complete with failure_layer none and partial lexical
coverage; that does not mean transport health is good. Keep semantic miss,
source omission and transport failure separate. No automatic retry,
credential refresh, increased timeout, backend fallback, ranking change,
production redeploy or new permission follows from classification.

Next #341: compare serial and existing fanout with a pinned catalog and
identical reader, measure successful as well as failed workers, and retain
runtime/time confounders. Do not infer the original intermittent failure's
cause from a synthetic error or a healthy subsequent query.

## Failure-stage evidence (#162, #341)

The workbench and hosted lexical reader annotate transport failures at
actual call boundaries, not by inspecting arbitrary SQL text or assuming
that an elapsed timeout is an FTS failure. The finite stages are
CONNECT_IDENTITY (including platform/token lookup on the workbench),
PROVENANCE, EXACT_LOOKUP (including exact hit source retrieval),
FTS_MATCH_RANK, and BIND_HITS. The innermost observed stage wins.
Optional failure_stage and stage_elapsed_ms accompany existing transport
class and worker elapsed_ms. Stage duration is measured monotonically
from stage entry to error, not server execution time. The journal
retains a stage only with valid transport metadata and a duration between
zero and the observed worker duration inclusive. Nontransport errors and
historical records remain unchanged. No stage is inferred when absent.

```mermaid
flowchart LR
    C["CONNECT_IDENTITY"] --> P["PROVENANCE"]
    P --> E["EXACT_LOOKUP"]
    E -->|Not exact| F["FTS_MATCH_RANK"]
    F --> B["BIND_HITS"]
    E -->|Exact| R["Return hit"]
    B --> R
    C -.-> J["On observed transport failure: stage + elapsed + class"]
    P -.-> J
    E -.-> J
    F -.-> J
    B -.-> J
```

This slice covers failed lexical queries. It does not expose successful
per-corpus stage timings in the journal or change the compact OTLP export.
Operator measurements use the existing bounded stage instrumentation
or explicit read-only diagnostic wrappers. Hosted deployment and exact
journal/Tempo verification are separate acceptance steps.

## Bounded outcome-complete pilot (#162, #341)

Capture all started lexical workers within a **completed captured federated
request**, rather than sampling successful HTTP calls only. In this pilot
the detailed record is opt-in through the existing trusted runtime's
deployment-local `REPO_SEARCH_LEXICAL_OBSERVATIONS_WINDOW` setting. Its
value is two UTC Unix-second integers `start:end`, end exclusive, with
a maximum interval of 1800 seconds. Missing, invalid, future or expired
windows do not collect detail. Prepared preview and ordinary CLI search
are unchanged; a trusted local diagnostic can explicitly use the same
capture context around a reader query. This is a time bound, not an
account-wide request quota or retention policy.

```mermaid
flowchart TD
    W["Finite operator diagnostic window"] --> A["Request-local capture"]
    A --> C["Every started lexical corpus worker"]
    C --> P["Logical phase and worker outcome"]
    P --> H["HTTP open to headers"]
    H --> B["Read body"]
    B --> D["Decode JSON"]
    H -.-> E["Observed error at actual boundary"]
    B -.-> E
    D -.-> E
    P --> J["Exact-ref private journal"]
    D --> J
    E --> J
    J --> R["Compact review excludes details"]
```

Record schema `theseus.lexical-observations.v1` under the optional
`lexical_observations` request field. Per-attempt identity, fixed route
class (reader or per-database), start sequence, relative monotonic offset,
local in-flight worker count, elapsed time and outcome are retained.
The count concerns only workers in this request, not server-wide
concurrency. Up to 64 attempts, 16 HTTP calls per attempt and eight
logical phases per attempt are retained; counters and TRUNCATED identify
omission. COMPLETE denotes retained observations for all started lexical
workers, not global service health. NOT_OBSERVED denotes no lexical worker
entered the instrumented path in a captured request. It does not cover
request-level aborts, context-only work, other HTTP traffic, or all service
requests outside the window. No cache/replica/socket identity is invented.

The logical phase includes the existing CONNECT_IDENTITY, PROVENANCE,
EXACT_LOOKUP, FTS_MATCH_RANK and BIND_HITS boundaries. HTTP OPEN_HEADERS
includes the client opening the request and receiving headers, not an
isolated TCP/TLS timer or server execution measurement. READ_BODY is
reading the body; DECODE_JSON is UTF-8/JSON decoding, not all downstream
pipeline validation. Preserve the observed elapsed duration, outcome,
configured socket timeout and classified transport error where available.
A timeout is not an exact deadline or an observed server completion time.
An allowed HTTP 404 may be an error in the open boundary and an accepted
return from the HTTP JSON helper. No timing is imputed for unentered
boundaries. Existing lexical failure rows remain authoritative for
retrieval coverage/status. No retry, rerank, timeout, provider or SQL
change.

Keep detailed data in private exact request-ref readback only, not search
results, routine recent-problem review or exported Tempo spans.
No raw query, SQL, response, source text, URL, credentials or exception
message is recorded by the collector. No new journal tables, service or
access grant. On current 50-corpus live-reader control, 450 HTTP calls
produced approximately 151 KB uncompressed JSON; indefinite detailed
capture is deliberately not enabled. Qualify the actual window and
journal budget before any persistent collection decision.

## Optional Hrana statement statistics

The existing single-statement /v2/pipeline read routes may return
`query_duration_ms`, `rows_read` and `rows_written`. The finite lexical
capture now retains these as optional `provider_statement_stats` on the
particular HTTP observation, not as retrieval inputs. Only the explicit
single execute + close response envelope is recognized. Counters must be
nonnegative JSON integers within uint64; duration must be numeric,
nonnegative and at most 10^12 milliseconds (a defensive observation
bound, not an SLA). Missing or malformed optional fields are omitted
independently, never filled with zero or used to reject otherwise valid
rows. Normal response decoding and error handling are unchanged. These
are observed wire statistics; a later SQL result decode or identity check
can still reject the result. Unreturned responses cannot supply statistics,
and a discarded HTTP observation cannot attach metrics to an earlier call.

The public historical libSQL implementation at
https://github.com/tursodatabase/libsql/commit/7708a43772e3cab4644771a404ab26681ebca28a
measures preparation, execution and row construction. This does not
establish the exact scope of the currently deployed proprietary service,
nor isolated CPU time. The difference between client and provider timers
is not pure network latency. Rows read is not a count of FTS matches.
No provider stats are emitted outside captured HTTP observations; the
existing finite window, caps, exact-ref privacy and compact review/OTLP
boundaries remain unchanged.

```mermaid
flowchart TD
    A["Observed HTTP call"] --> B{"Execute + close response received?"}
    B -->|Yes| C["Validate optional provider statement metrics"]
    B -->|No| D["No provider duration observed"]
    C --> E["Same private HTTP observation"]
    D --> E
    A --> F["Existing response decoder and retrieval semantics"]
```
