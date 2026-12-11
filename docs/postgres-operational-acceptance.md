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

### Network pressure observation (#461)

The same project GET now separately reports `data_transfer_bytes`, the
provider consumption period and an explicit Free-plan planning limit of
5,000,000,000 bytes per project (Neon Free FAQ and actual December 10 alert).
The nested `network` status is independent of logical storage: a failed
branch lookup does not erase a valid project transfer observation. The
existing v1 storage fields and status remain unchanged; `network_status`
reports completeness of the separate meter. Provider meter age is UNKNOWN;
local observation time is not evidence that the underlying meter is fresh.
The optional pure `network_plan` helper reserves 1 GB (20%) and rejects an
unknown/expired period, locally stale snapshot (>10 minutes), negative or
missing reservation, or planned total above 4 GB. `PLANNING_OK` explicitly
means NOT_AUTHORIZED for live intake. Neither this observer nor the planning
helper changes provider quotas, protected loader authority, traffic routing,
credentials or billing. No automatic new intake is authorized by this result.

### Incident guard (#465)

The existing main-only protected materialization workflow observes the selected
project's transfer meter before resolving the loader URI. Gateway publication
checks both the selected project and shard 01. At or above 80% of the 5 GB
planning limit, or if the meter/period is unknown, the operation is vetoed;
verify and materialize both obey this guard. `NO_VETO` is not admission or
an estimate of total operation bytes: existing authority, immutable identity,
storage checks and all other gates still apply. Provider meter lag is unknown;
this is a conservative negative guard, not a strict quota guarantee.
Each loader/gateway guard has an independent runner finalizer before URI
resolution. Its separate transfer-check-outcome receipt binds run, revision,
shard roster and step outcome; incomplete, missing, oversized, malformed or
inconsistent raw evidence is CHECK_INCOMPLETE with no provider verdict.
Only an observed NO_VETO plus successful check permits subsequent existing
gates. The raw receipt is retained separately. A runner that cannot finalize
(e.g. hard cancellation) cannot produce this evidence; do not infer a verdict.
No management credential is added to serving. Existing capacity workflow runs
at 17 minutes past every fourth UTC hour; it retains the independent observation
receipt, emits warnings and separately fails the pressure step for >=90%.
No data-plane query, wake-up or automatic quota reset/upgrade is performed.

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

## Candidate intake before catalog activation (#457)

The serving catalog is the selection authority, not a loader queue. A new
immutable release must first be independently prepared and qualified against
an inactive candidate snapshot; loading it must not select it for production.
The current reader already selects only the exact artifact identity and split
pin in its request catalog. Two different generations of one source may
therefore coexist, subject to the existing inventory and capacity limits.

The first offline preparation slice uses a reviewed file at
`producer/intake-candidates/<source-id>.json` with exactly these fields:

- `schema`: `theseus.repo-search.intake-candidate.v1`;
- `base_catalog_sha256`: exact digest of the current accepted catalog;
- `replaces_artifact_identity`: exact predecessor, or null for a new source;
- `shard_id`: explicit ordinary configured shard (`01`–`09`), not a host,
  credential, or automatic capacity exception;
- `corpus`: the exact prospective accepted-catalog row, including immutable
  release tag/assets, descriptor/runner, artifact/fingerprint/split pins.

The registry is separate from the serving catalog. `load_intake_candidate`
constructs an in-memory full candidate snapshot and rejects stale base,
predecessor drift, duplicate identities, malformed pins, and the dedicated
Poincare shard. The current catalog is never rewritten. `prepare_candidate`
uses the same immutable-package verification, split reconstruction, exact
split-pin check, CSV export and FTS controls as the accepted preparation path.
It writes only into its caller-owned fresh scratch directory, has no SQL
loader or provider credential, and is not wired into the protected workflow.
The tests exercise the actual package and projection code with a fake release
transport, not live provider state. No candidate registry entry is admitted
merely because this parser exists.

Remaining lifecycle gates: verify actual immutable release and exact split
receipt; review candidate placement/capacity against existing shards; qualify
main-pinned candidate materialization and gateway visibility without changing
active selection; separately verify Kusto and local DuckDB context; bind new
versioned coverage receipts to the exact PostgreSQL generation and graph pins;
review and activate the catalog only after those checks. A replacement may
need a different existing shard from its predecessor, but changing active
placement or retiring the old generation remains a separate reviewed step.
Historical Turso receipts keep their route; the explicit PostgreSQL witness
primitive requires lexical FOUND plus the existing graph and identity gates.
Neither primitive changes current receipt capture/validation or cloud state.

## Direct GitHub Actions delivery to the GCE reserve (#465)

Run **Transfer prepared corpora to GCE** from main, with the successful main
**Prepare reserve corpus offline** run ID. For an independent connection test
use the input smoke. Example:

    gh workflow run reserve-iap-transfer.yml --ref main -f source_run=smoke

No exe.dev or intermediate storage participates in the data path. The delivery
job verifies every stage checksum, bundles the stages, and compares SHA-256 on
the actual destination. The file is in the dedicated CI user's home directory;
delivery does not load PostgreSQL or activate any generation. The operator
retires the bundle after verified import. The source run and artifacts must
still be available on GitHub (currently three-day artifact retention).

The repository variables RESERVE_GCP_PROJECT, RESERVE_GCP_ZONE, RESERVE_GCP_VM,
RESERVE_GCP_KNOWN_HOST, RESERVE_GCP_WIF and RESERVE_GCP_SA hold nonsecret
deployment coordinates and the pinned VM SSH host key. Google WIF trusts the
repository/owner IDs, main ref, workflow_dispatch event and this workflow path,
not a particular Git commit. CI uses the existing non-admin OS Login identity
and instance-scoped IAP TCP22 authorization; it has no database or cloud
administrator role. PRs and other workflow paths cannot obtain that identity.
Changing ordinary workflow code in main does not require updating IAM.
