# PostgreSQL serving operational acceptance (#401)

Data restoration and operational acceptance are distinct. At the 2026-12-10
checkpoint the native broad search covered 56/56 (request
33362f645cc8439e835bcf40198fb3b2), journal and Tempo matched. The initial
trace had only three aggregate spans. This implementation addresses the
observed operational gap without a new serving topology or credential.

## Request policy

Based on Session Search at 393d14c1e5a260abb511e0925cc474e27f4b77de
(router/handler.mjs, telemetry.mjs and failure matrix), preserve pinned
retrieval, explicit partial coverage and bounded retries. The single-DSN
Postgres gateway reads generation receipts and actual table/foreign-server
metadata in the same inventory transaction. A mixed or unrecognized placement
is unknown, not a guessed shard. No host or server credential is exported.

Each request shares a 22-second monotonic read budget (from the trace start
when recorded) and eight existing workers. New reads are refused after the
budget; libpq connect timeout is reduced to remaining whole seconds, maximum
8, minimum 2; PostgreSQL 17 transaction timeout uses remaining milliseconds,
with the existing statement limits (5s inventory, 15s generation). One retry
per known physical shard or shared gateway-connect domain, only for explicit
statement/connection timeout or known transient lost-connection SQLSTATE,
and only with at least four seconds remaining. A generic FDW connect failure,
unknown driver error, explicit cancellation, authentication/permission,
integrity or pin mismatch is not blindly retried. Inventory is one shared
snapshot, including a failed refresh. No stale-generation fallback, retry
of writes, or retry of context/browse. A persistent connection failure may
shed later queued reads for that route; in-flight work is not canceled.
This is request-local load shedding, not a measured physical outage or a
cross-request circuit breaker. A slow corpus does not mark its entire shard
down. Healthy hits survive explicit degraded coverage.

The budget bounds admissions, connect and server-side transactions, not a
guarantee against arbitrary socket stalls, host cancellation, graph work
or journal/export time. The 30s hosting limit remains a separate bound.
Latency, coverage and actual deadline behavior require protected canary
qualification before activation.

## Observability

Always-on bounded PostgreSQL lexical-attempt receipt in the existing exact
private request journal. It records source/artifact/generation pins, observed
physical shard or unknown, connection scope, attempt number, stage, monotonic
start/end offsets, outcome and categorical error. Failed pin/admission are
SKIPPED, not fabricated executions. The receipt is bounded to 160 rows;
failures/retries take priority over successful first attempts, truncation
and total counts explicit. Public response adds only retry count and capture
status; the operator can retrieve exact details by request_ref. COMPLETE
capture is not a proof of complete retrieval. Recovered retries are included
in the existing recent-problem review without exposing bulky attempt rows.

Existing OTLP trace and journal share request_ref and trace_id; actual
attempt spans are children of the federated query span, with bounded 32 KiB
wire payload, explicit observed/omitted counts, prioritized failures/retries.
No SQL, query, result text, raw error or credentials exported. The delivery
receipt alone is not proof of storage in Tempo. Journal and exporter failures
remain separate from the query result. Context reads retain the single-attempt
path; this slice instruments lexical federation, not every graph stage.

## Capacity

Provider logical bytes and branch limit bytes are distinct from local
pg_database_size and stale synthetic storage metrics. Observe the Git-owned
roster using the existing protected main Neon control-plane key, fixed GET
project/branch endpoints, no SQL or compute activation. WARNING >=80%,
CRITICAL >=90%, FULL >=100%; missing or invalid values UNKNOWN. Partial
provider failure retains known rows and reports DEGRADED. No threshold
automatically upgrades the plan, deletes data, or modifies a shard. Existing
loader reservations remain unchanged.

Manual `postgres-capacity.yml` reports all shards; successful existing
materialization records selected-shard provider metadata as a separate
observation, which can lag actual SQL writes. No new periodic schedule or
credential. Readback on 2026-12-10: ten READY branches, logical bytes by
shard 01..10: 692174848, 531120128, 404594688, 573014016, 598007808,
493912064, 573300736, 546258944, 240541696, 872341504. Each limit
1073741824 bytes. Shard10 WARNING 81.24%, no additional corpus assigned.

## Qualification

Deterministic tests cover exact pin, one retry per failure domain, no retry
on auth/integrity/unknown, deadline admission, inventory failure, unknown
placement, healthy partial results, trace correlation/truncation, provider
capacity identity and degraded readback. The existing hosted PostgreSQL
fixture exercises real FDW destination absence (only the disposable local
fixture), healthy results, restoration, and an actual PostgreSQL timeout
followed by a fresh exact-generation read. No production shard is disabled.

Source changes and fixture results do not prove live rollout. Final
acceptance requires hosted CI, protected runtime qualification, existing
alias/rollback/auth preservation, native 56/56 plus Poincare, independent
journal and Tempo readback and actual capacity workflow receipt. #401
remains open until these gates pass.
