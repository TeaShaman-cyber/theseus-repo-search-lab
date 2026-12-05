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
