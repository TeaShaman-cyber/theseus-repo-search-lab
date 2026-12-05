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
