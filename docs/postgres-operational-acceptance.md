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
loader or provider credential. The reviewed main candidate preparation workflow
produces a separate, explicitly inactive stage. Registry admission alone does
not establish live provider state or permit catalog activation.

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
These primitives do not change current selection receipt capture/validation.
An inactive import does not change the active catalog, routes or old generation.

### Operator runbook: stage an inactive candidate

1. Merge the reviewed registry row and dispatch
   `gh workflow run postgres-candidate-prepare.yml --ref main -f source_id=SOURCE_ID`.
   Confirm successful main workflow_dispatch, exact head revision and artifact
   digest; verify the archive checksum and PREPARED_NOT_ACTIVE receipt.
2. Use the same direct transport workflow as for accepted corpora:
   `gh workflow run reserve-iap-transfer.yml --ref main -f source_run=RUN_ID`.
   It accepts the explicit candidate preparation workflow path, selects the
   current successful attempt, checks one candidate archive and summary,
   and retains the distinct inactive-candidate envelope. No IAM change.
3. On GCE use the existing private postgres-owned staging directory, exact
   verified delivery bundle and operator loader described below, but add
   `--candidate --expect-count 1` (instead of the ordinary count option).
   The reviewed registry must designate local shard 01. The loader binds the
   prospective catalog, checks the exact generation and existing capacity
   limits, and imports into a separate generation schema. A normal accepted
   import rejects this envelope. Verify the committed receipt and positive
   and negative restricted-reader controls; do not switch serving routes.
4. For Kusto use the same independently verified **main** preparation archive
   in private scratch, safely unpack with `unpack_stage(..., candidate=True)`,
   then run the existing governed operator with
   `python scripts/materialize_kusto_graph.py --source SOURCE_ID --candidate-stage WORK --prepare-revision PREPARE_SHA`.
   Use the existing configured Kusto cluster/database and owner wrapper.
   The graph loader checks the current registry, stage and graph receipt,
   node dictionary, typed edges and exact readback. The existing Layerbase
   graph loader/verify functions consume those same verified CSVs; retain
   all previously selected graphs. No Lean rebuild is required.
5. The candidate still needs scoped positive/negative graph and source
   witnesses and a reviewed versioned selection receipt before activation.
   Do not substitute catalog selection for pre-selection testing.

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


### Operator runbook: add an accepted corpus to GCE

This is the ordinary path for an already accepted source with an immutable
release and a split pin in `producer/accepted-corpora.json`. A completely new,
not-yet-accepted source first follows the producer and candidate lifecycle
above (#457); pre-selection staging and catalog selection are separate. Do not
skip candidate qualification by labeling an unaccepted source accepted.

1. Prepare the source on GitHub Actions (for each source ID, from main):

       gh workflow run postgres-reserve-prepare.yml --ref main -f source_id=SOURCE_ID

   Keep the returned run ID; `gh run watch RUN_ID --exit-status` must succeed.
   The run records the exact preparation revision, stage checksums, catalog
   digest, release identity and scorer controls. For a repeat transfer, use the
   existing successful run if the artifacts are still retained (three days).
2. Deliver that run directly to the existing GCE VM:

       gh workflow run reserve-iap-transfer.yml --ref main -f source_run=RUN_ID

   Wait for success and keep the delivery run ID, attempt, archive byte count
   and SHA-256 from the job log (`gh run view DELIVERY_RUN_ID --log`). Obtain
   the trusted preparation revision from
   `gh run view RUN_ID --json headSha --jq .headSha`. No Drive, Cloud Storage,
   external IPv4, relay host, or changes to IAM are required.
3. On the existing GCE VM, install the reviewed loader source from the current
   main revision in a root-owned versioned directory
   `/opt/theseus-repo-reserve/releases/REVISION/code`. Use the existing
   portable Python 3.12 and locked driver in
   `/opt/theseus-repo-reserve/runtime`; never replace the running reader's
   versioned directory. The authorized operator (not the CI user) copies the
   exact delivered bundle from the CI user's home to a private, postgres-owned
   working directory outside the database data directory. Derive the CI home
   with the existing OS Login service account identity. Record and independently
   compare the full bundle SHA-256 before importing.
4. Run the sequential loader as the local PostgreSQL administrator, not from
   GitHub Actions. In the following command, CODE is the root-owned reviewed
   loader tree, BUNDLE is the postgres-readable private bundle path, HASH is
   its verified delivery SHA-256, PREPARE_SHA is the reviewed preparation run's
   head SHA, and COUNT is its expected stage count (one for a single source).

       sudo -u postgres env PYTHONPATH="$CODE:$CODE/src:$CODE/research/stateless-serving:/opt/theseus-repo-reserve/runtime/site" /opt/theseus-repo-reserve/runtime/python/bin/python3.12 -B "$CODE/research/postgres-postings/reserve_import_bundle.py" "$BUNDLE" "$HASH" --prepare-revision "$PREPARE_SHA" --expect-count "$COUNT"

   The importer checks the exact bundle and each stage, unpacks only one source
   at a time, verifies catalog/release/split/generation provenance, and invokes
   the transactional local loader. It stops on the first failure without
   undoing earlier verified generations. For a mixed, explicitly authorized
   historical delivery, repeat `--prepare-revision` for each exact trusted
   revision. On resume, repeat `--only SOURCE_ID` for the still-missing sources
   after checking committed receipts. Retain the original bundle until all
   intended generations are verified; use a supervised unit and durable logs
   for long batch imports. The 16 GiB database ceiling and 8 GiB free disk
   headroom are enforced; stop rather than buy resources automatically.
   The local loader has a 15-minute per-statement limit for the small GCE
   VM; remote import limits and ordinary search deadlines are unchanged.
   A statement timeout rolls back the current generation, not previously
   verified generations. Resume from the committed receipt inventory.
5. Check the actual committed generation receipt and a positive/negative
   witness with the restricted reader; then qualify the intended MCP and CLI
   route and graph/context coverage. A successful import alone does not switch
   the serving route. Retain Neon until the replacement is qualified. After
   all intended sources are accepted, remove only that delivery's temporary
   files and record the import/serving receipts in the covering Issue.

The migration path uses existing accepted artifacts. New source generation,
candidate selection and production activation remain governed by their own
acceptance steps. The permanent Actions connection is independent of those
steps and is reusable without reconfiguring Google IAM.

### Local GCE lexical Top-K cost (#465)

The local physical reader uses an inlineable term-filtered postings CTE,
indexed positional phrase checks, and transaction-local JIT disablement.
Before joining the sources table, it selects the best K BM25 scores **with
all ties at the score boundary**. It then applies the unchanged deterministic
score/path/line/doc ordering and hydrates only the selected documents.
Remote FDW retains its previous materialized candidate plan. The generation
manifest, scorer, read-only snapshot, worker count and 22-second budget do
not change. A large equal-score boundary can still require many source
reads; this is not a guarantee of complete coverage for arbitrary queries.

Observed on the existing GCE e2-micro, 2026-12-12: the discovery/coverage
query "monotone Boolean function" reproduced 37/56 in 21.036s. JIT off alone
gave 43/56 in 22.829s. Candidate inline/score-boundary/JIT-off plan gave
56/56 in 16.064s, with the same five returned candidates on this witness.
On FLT the warm plan reduced source index probes from 4462 to 20 with
identical ranked rows. Read-only candidate checks for T_real_cos and
CovByVAdd also covered 56/56 (13.929s and 5.289s). These are measured
witnesses, not a universal latency or availability bound.

### Bounded context read-ahead (#465)

The remote context reader previously made 25 sequential lookup HTTP calls
for the Fourier control. Reusing the connection reduced elapsed time but
not the number of transactions. The batch adapter now reads at most four
node identities at a time using a fixed parameterized lookup template.
For exact-location projections it selects a source row only when the
existing path/extent/hint predicate identifies exactly one row. Other
projections prefetch node metadata only. Large rows and long IDs are
not marked missing: they use the original exact lookup. Read-ahead is
request-local, preserves generation validation, and does not change graph
or token-budget semantics. SQL size guards keep the batch well inside the
existing transport response limit; no arbitrary SQL or extra permissions.

Qualification: PostgreSQL fixture compares exact source/node results for
qualified, unqualified, ambiguous, missing, oversized and incorrect extent
cases. Upgrade the GCE reader first, retaining the existing catalog digest
and previous snapshot; older MCP/CLI clients still use the old templates.
Then qualify a protected Preview and the installed CLI against the same
Fourier context, comparing complete evidence and observed lookup counts
before activating the MCP. Keep the prior reader and deployment for rollback.

References: PostgreSQL 17 documentation (GCE runs 17.12), Using EXPLAIN
(https://www.postgresql.org/docs/17/using-explain.html) and array comparisons
(https://www.postgresql.org/docs/17/functions-comparisons.html);
Psycopg pipeline rationale
(https://www.psycopg.org/psycopg3/docs/advanced/pipeline.html).
The relevant cost is the HTTP round trip as well as local SQL execution;
database pipeline mode alone would not eliminate the inter-service calls.

### Physical source-location index (#465)

The local GCE reader's exact source binding uses path and line extent.
A non-unique B-tree on `(source_path, source_start_line, source_end_line)`
supports that predicate without indexing full text. It is a physical
optimization outside the hashed generation layout: the schema/finish
templates, generation ID, logical rows and scorer remain unchanged.
New local imports and replays ensure and validate the index before
capacity/readback acceptance; remote Neon imports remain unchanged.

On the existing GCE host, use the same local operator route and reviewed
versioned loader code as above. Run `physical_indexes.py --source mathlib-analysis`
first, with the existing PostgreSQL administrator and pinned Python/PYTHONPATH;
then `--all` for the active exact catalog if the pilot qualifies. The utility
verifies the generation receipt, shares the loader advisory lock, checks
capacity/headroom and commits one generation at a time. It validates the
index shape and validity, including on replay. A regular B-tree build is
appropriate for these immutable tables: it permits ordinary reads, not
concurrent writes; the loader lock and bounded lock/statement limits apply.
No reader restart or catalog selection is needed. Failure rolls back the
current transaction; do not silently drop or rebuild a conflicting index.

Compare the same read-only EXPLAIN (ANALYZE, BUFFERS, TIMING OFF) before and
after and verify actual context/search parity. Index selection is planner
dependent; do not force index scans or claim a universal speedup.
References: PostgreSQL 17
https://www.postgresql.org/docs/17/indexes-multicolumn.html
and https://www.postgresql.org/docs/17/sql-createindex.html.

### Indexed suffix resolution (#465)

A direct GCE profile of the same broad discovery found 56 suffix scans
consuming 13,795 ms in aggregate (two workers), compared with 3,922 ms
for ranked retrieval and hydration. A leading-wildcard LIKE cannot use
a normal B-tree. For the existing unescaped ASCII-folded suffix
statement only, local physical search reverses both operands and uses
a C-collation expression index on reverse(translate(id,...)).
Reversal preserves unescaped LIKE wildcard semantics; existing direct
ID precedence, ambiguity handling, ordering, escaped predicates and
remote FDW behavior are unchanged. PostgreSQL fixtures compare old/new
results against SQLite including Unicode, wildcards, backslashes,
spaces and ambiguous matches. New local imports ensure both physical
indexes. Backfill with the reviewed physical_indexes.py utility; index
shape, generation and capacity checks apply. No extension, altered
generation hash, new server setting or added resource. ANALYZE collects
statistics for the expression index. Qualify against live old/new
read-only plans and broad search before switching the reader.

References: PostgreSQL 17
https://www.postgresql.org/docs/17/indexes-types.html
https://www.postgresql.org/docs/17/indexes-expressional.html
https://www.postgresql.org/docs/17/functions-matching.html.

### Physical declaration-name index (#465)

End-to-end audit in #465 (comment 7672588528) found exact-name lookup
still using sequential scans despite the existing ID and reversed suffix
indexes. All 56 accepted local generations lacked a leading-name B-tree.
The local loader and reviewed backfill now ensure a non-unique B-tree on
`nodes(name)`, with validity, shape, column collation and operator class
readback. No change to exact-name ambiguity, ordering, logical rows,
generation pins, remote import layout or ranking. Existing `--source`
pilot and `--all` backfill share the loader lock and capacity guards;
receipts also report `name_index_bytes`. The fixture covers duplicate,
case-distinct, unique and absent names, idempotency, actual index use and
wrong-shape rejection. Measure the live MCP before and after the pilot;
local index use alone does not establish end-to-end acceleration.

### Request-local PostgreSQL connections (#465)

The local catalog search opened one Unix-socket PostgreSQL connection per
corpus (56 in the current accepted catalog). A bounded request-local session
reuses at most two connections, one per active read. Each corpus still opens
its own REPEATABLE READ READ ONLY transaction, revalidates the generation,
and applies the existing transaction-local timeout/search path/JIT settings.
Connections are returned only in autocommit/IDLE state; errors discard them
before retry, and request exit closes all leases. The admission gate, read
deadline, existing credentials and FDW/remote paths are unchanged.

Live read-only ABBA pilot on the same GCE reader/catalog, 2 workers:
monotone Boolean function fresh 1696ms / reused 1015ms / reused 1188ms /
fresh 1775ms; CovByVAdd reused 505ms / fresh 1002ms. Full response digests
match across both routes; 56/56 sources and 56 vs 2 connections.
This is a warm control, not a cold-cache latency guarantee.

Negative controls: replacing all length lookups by a materialized CTE
initially appeared faster, but reversed order gave 3749 vs 3530ms for
monotone and 6289 vs 1202ms for CovByVAdd. Rejected unconditional CTE change.
Candidate coverage tokenization took 35.6ms for 1061 candidates/778493 bytes;
not a priority. The e2-micro has 0.25 sustained vCPU and 1GiB, with
30GB pd-standard; raising concurrency or work_mem has no measured warrant.

References: SQLite FTS5 BM25
https://www.sqlite.org/fts5.html ; PostgreSQL 17 CTE/resource/EXPLAIN docs
https://www.postgresql.org/docs/17/queries-with.html
https://www.postgresql.org/docs/17/runtime-config-resource.html
https://www.postgresql.org/docs/17/sql-explain.html ;
Google shared-core https://docs.cloud.google.com/docs/compute-area/vcpus .
Exa, Parallel and Tavily identified pg_textsearch and pg_fts (index-stored
BM25 statistics and exact top-k pruning); potential future experiments,
not installed or claimed compatible with our SQLite scoring contract.
https://github.com/timescale/pg_textsearch
https://github.com/gburd/pg_fts

### Same-request GCE timing receipt (#465)

Authenticated `/v2/search` responses may include `x-theseus-search-timing-v1`.
The optional bounded JSON header contains handler wall milliseconds, captured
attempt count, worker elapsed sum and exact lookup, lexical rank and binding
phase sums. It reuses the bounded lexical capture, omits truncated or absent
measurements, and contains no query, source ID, row data or SQL. Older servers
and clients retain the original result contract. Invalid timing headers are
ignored; the strict result/generation validation remains unchanged. The Preview
adds only validated aggregates and the number of observed timing responses to
the existing request journal and root trace. Worker sums overlap and are not
wall durations. HTTP exchange minus handler time is residual transport/client
work, not pure network RTT. The root span still ends before synchronous OTLP
export; no synthetic remote span or unverified clock alignment is introduced.
Qualify GCE first, then protected Preview and native MCP with exact journal and
Tempo readback before claiming active end-to-end observability.

### Versioned live deployment profile (#465)

The 2026-12-13 rollout exposed three distinct configuration drifts:
ExecStart changed without its release-specific EnvironmentFile, the Preview
lost its OAuth selectors, then it silently selected Turso instead of GCE.
See #465 comments 7673543341 and 7673588503. Keep the six nonsecret Preview
selectors together in `research/stateless-serving/deployment_profile.py`.
The existing sensitive Preview values remain in their current provider store;
do not export, copy, print or rotate them for routine deployment.

**Preview**: use a clean, reviewed exact revision, the existing replay and
`stage_preview.py --journal` without `--graphs-cache` (Layerbase is remote).
Retain the existing verified project link in the disposable stage. Run the
following from the source checkout; the governed CLI path is fixed in the profile:

```sh
python3 -B research/stateless-serving/deployment_profile.py preview \
    --stage "$STAGE" --revision "$REVISION"
```

This emits a plan only. The profile checks project/team identity, staged
journal revision, required catalog/route files, region, invocation envelope
and absence of local graph bundle. The prior staging receipt attests
source and data identity; the plan is not a replacement for that receipt.
After reviewing the plan and confirming current provider project/protection,
execute its explicit argv through the existing governed CLI in the stated
cwd as a separate authorized operation. Do not evaluate untrusted shell text.
The planner has no deployment execution capability; its command targets
only an unaliased Preview. No upload, alias assignment, secret management
or protection changes are performed by the script. Independently
read deployment READY and exact revision, qualify protected raw host and
OAuth boundary, retain both previous alias targets, then perform authorized
alias cutover and native lexical/context acceptance. Require correct
`lexical_route=gce-reserve`, expected catalog identity, full coverage, journal
revision and matching Tempo trace. Roll back both aliases if these fail;
record explicit degraded graph/context behavior separately.

**GCE**: maintain a new release directory, a new release-specific
EnvironmentFile copied using the existing root-only mechanism (only
revision paths change), and the corresponding systemd drop-in as one
versioned change unit. Retain the old paths and config for rollback. Do
not mutate secrets, database roles or snapshot selection. Before switching,
verify the proposed exact paths with:

```sh
python3 -B research/stateless-serving/deployment_profile.py gce-plan \
    --revision "$REVISION" --entrypoint "$ENTRYPOINT" \
    --pythonpath "$PLANNED_PYTHONPATH" --environment-file "$ENVFILE"
```

Only the nonsecret path values are inputs. Confirm the new module imports
with that actual planned Python path and existing pinned interpreter before
restart. After the switch, run the checker on GCE as the existing reader OS
identity, from the staged/installed checked script:

```sh
python3 -B deployment_profile.py gce --revision "$REVISION"
```

The live checker requires active/running, a stable process ID, the exact
entrypoint, three leading code paths and the expected release-specific
EnvironmentFile. It prints only status, revision and PID, not process
environment. PATHS_VERIFIED is a configuration check, not a health probe.
Require a real native MCP witness with matching journal and Tempo before
declaring activation. Preserve the previous service configuration and
restore it on startup or semantic failure.
