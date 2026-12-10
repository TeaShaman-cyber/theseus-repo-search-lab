# Exact postings PostgreSQL research candidate (#401)

This is a non-serving research slice, not a production schema or an
activation workflow. It uses standard PostgreSQL and preserves exact FTS5
unicode61 positions even above tsvector limits. The original accepted
release and catalog stay authoritative. No new provider dependencies,
credentials or serving routes are introduced.

## Reproduce

Use the repository's verified accepted release recovery and split projection.
For this research exporter the three physical files must match the
version-controlled coverage receipt byte-for-byte, and that receipt must
match the catalog split pin and artifact identity. Different physical
layouts fail closed; qualification of alternative layouts through the
canonical logical verifier is future work. Use an owned private quiescent
scratch directory. Reject any SQLite WAL/SHM/journal sidecar, then open
only the verified immutable main-file bytes. Use fixed names under a fresh
private working directory: split/ contains the three files, source-id.txt
contains the catalog source ID. There are no caller-controlled CLI paths.
Set PYTHONPATH to the repository root and its src directory, then run
the repository's research/postgres-postings/export.py from the private
directory (no arguments). Copy schema.sql, load.sql and finish.sql into that directory, and the
canonical scorer.sql from ../stateless-serving/pg_reader/. Run verify.py prepare there (no path arguments).

Run load.sql from that private run directory against a **disposable**
PostgreSQL 17 database with an existing authorized psql route. It creates
a fixed fresh candidate schema in one transaction, never overwrites an
existing schema. Run query.sql in the same directory through psql, redirect
stdout to query.out, then run verify.py verify there. The verification
preparation refuses pre-existing receipts/transcripts and emits a fresh
run identity that must match the executed transcript. Do not select
this schema in a live catalog. The caller owns temporary data cleanup and
connection setup. Export uses the existing provenance validator for
legacy and v2 revision columns and normalizes their names to source_revision.

The scorer accepts a JSON array of tokenized phrases (hex encoded in the
psql test harness), AND/OR mode and fixed top20. It counts contiguous
occurrences within one field, preserves repeated query phrases, computes
document-level phrase DF/TF and SQLite FTS5 BM25, including the nonpositive
IDF floor. The added final source-ID tie-break is diagnostic; existing
public search_connection exact lookup, binding, limit/tie semantics and
request-level provenance still need independent parity.

## Measured CLRS witness

Source main e5ef3512d92bef04c8987768218ad896949b311d; accepted artifact
330a626b36463b97354271588e49dbbae28659b8e48e410f74a8a621e1f44034;
split pin 7f3b99a1843a3dea7104df5e47724458d5259ddf4ed609718d3b165071ac6933.
Initial full recovery timed out during split validation at 110s; all three
staged bytes independently matched the trusted coverage receipt. This is
exact-byte identity evidence, not completion of the timed-out full verifier.

Actual disposable local PostgreSQL 17.12 image
postgres@sha256:e711be2c7ff64c9eb8883fc87571621be6caa2f943d825a49e5d20ac5b0221d7,
network none, 1.5 CPUs/1500 MiB. 24,846 source rows, 979,520 posting
groups, 2,386,363 positions; max field frequency 409, 15 groups >256.
Exact ordered CSV-value readback of all five tables. Relation total
178,577,408 bytes (170.30 MiB), original SQLite 59,383,808 bytes (56.63 MiB).
First measured load used equivalent v1 revision columns and original
eight metadata rows; exporter later adds the split pin and normalized
revision column names. All other CSV bytes independently unchanged.
43/43 result counts, Top20 membership/order and scores match reference
within rel_tol=1e-12, abs_tol=1e-13; maximum absolute score error
3.552713678800501e-15. Median 9.864 ms, range 0.815–94.508 ms,
local persistent psql; not Neon or MCP latency. Raw aggregate controls
and readback counts checked in, no corpus texts or credentials. Zeta23
prior live Neon evidence in #401 comment 7552542560.

## Boundaries

Research only. No independent reader role, generation sealing, CI
deployment, production routing or Grafana acceptance yet. Existing
PostgreSQL QA donor from Session Search uses the same pinned image.
This slice adds deterministic Python tests and actual SQL parity controls;
SQL coverage/CRAP, privilege isolation, orchestration, portable
candidate selection and full hosted MCP are separate remaining gates.

Final implementation replay: accepted byte-pinned export, normalized revision
columns and added split pin; fresh disposable database in the same isolated
local container, 43/43 query controls, maximum error 3.552713678800501e-15,
median 6.616 ms, relation total 178577408 bytes. All five tables independently
read back in full; final nine metadata rows include exact catalog split pin.
Focused regression tests 3/3, Ruff and Mypy on changed Python PASS;
repository dev/check 1221 tests PASS (existing shared SpecD toolchain linked).
No full SQL CRAP or hosted MCP acceptance claimed.


## Serving capability donor

Session Search #64 / merged PR #66 and its terminal receipt
receipts/064-federated-serving-final.public.json demonstrate independent
SQL-created serving logins with no neon_superuser membership, bounded
reader capability and no direct raw-table SELECT. Reuse the authority
pattern in sql/neon/002_federated_shard_privileges.sql and the separate
READY/activation capabilities in migrations 005/006, not the existing
credentials, role names or schema. Repo Search still needs its own
generation-bound search/context/identity functions and independently
qualified reader. No live role change in this research slice.

## Automated parity QA

The PostgreSQL postings parity workflow runs `tools/ci/postgres-postings`
on GitHub-hosted pull-request runners using a disposable PostgreSQL 17
service (digest-pinned image, runner-local dynamic port, TCP health
check, no cloud credentials) and a synthetic SQLite FTS5 fixture.
Actions owns service startup and teardown; the shell endpoint only
connects to the dedicated loopback test database and removes its scratch. It compares all five CSV-value tables, then verifies
a fresh SQLite-derived oracle against actual SQL results. The fixture
exercises phrases across field boundaries, frequency 403, repeated
terms, Unicode, punctuation-only phrases, AND/OR, missing hits, common
terms and deterministic ties with more than 20 candidates. The runner cleans up the service; the endpoint removes its own scratch. This is a
parity gate, not evidence of live Neon import, SQL CRAP, generation
lifecycle, reader authentication or hosted MCP acceptance.

## Accepted generation materializer

The same Actions-managed PostgreSQL service also recovers the actual
accepted Bignum release with `ensure_local_corpus`, rebuilds its split
with the canonical logical fingerprint verifier (including FTS postings),
and requires the accepted catalog split pin. The internally generated
receipt is checked byte-for-byte before CSV export; this supports an
equivalent physical SQLite layout without trusting caller-supplied receipts.

`materialize.py` imports the five tables into a generation-addressed schema
using the existing locked psycopg driver. Full generation SHA-256 binds
source, artifact, split pin, layout SQL and every CSV file; the schema
encodes all 256 bits in base32. The transaction takes a generation-specific
advisory lock, imports, verifies exact ordered CSV values, and compares
live scorer results against the fresh SQLite oracle before storing the
VERIFIED receipt. Replay checks the existing receipt and data, without
recreating the schema. The caller must own the verified quiescent stage and
connection. This is data verification, not enforcement of immutability
against the database owner, a reader grant, or production activation.

Hosted acceptance deliberately fails the first search oracle and checks
rollback, then imports the same accepted corpus and repeats from a fresh
connection. The receipt contains only hashes, counts and aggregate parity.
No Neon credentials or serving changes are involved. The next serving
increment must bind the catalog to the generation identity, establish
independent restricted runtime access, and qualify actual hosted MCP reads.


Hosted Bignum acceptance runs 48388440610 (604687f) and 48388763650
(0402d78; identical source tree, main-aligned ancestry) succeeded.
Receipt: 153 nodes, 499 sources/lengths, 8816 postings, 9 metadata rows;
38/38 scorer controls, rollback and independent replay verified. The
workflow uploads its own hash/count-only receipt. No exe.dev database
integration run is required or supported by the hosted fixture endpoint.

## Generation-pinned lexical reader

The candidate reader reuses the existing exact lookup, source binding and
SearchHit construction. Its request transaction is read-only and repeatable
read. One identity query binds the generation receipt, manifest, metadata
and normalized revision columns to the caller's accepted catalog entry
and independently supplied generation pin. Fixed internal lookup templates
preserve SQLite ASCII-only LIKE behavior and binary tie ordering. The
existing scorer CTE is reused with bound tokenized phrases and limit 1..50.
No arbitrary SQL interface or cloud credentials are exposed.

The hosted canary compares complete SearchHit records with the recovered
SQLite split (score tolerance only), in both modes and four result limits.
It exercises exact, lexical, empty and wrong-pin results. This is a
candidate lexical adapter; graph federation and independently qualified
runtime access are not deployed or claimed by this experiment.

## MCP federation bridge

The existing Federation accepts a trusted catalog search implementation
and a request-scoped search connection factory. Defaults remain the
existing Turso reader. PostgreSQL routing maps exact accepted corpus
entries to independently supplied generation IDs; missing bindings
are explicit unavailable coverage, never a fallback to Turso. The
request snapshot supplies logical metadata/column names to the existing
graph/context helpers; only fixed lookup templates are translated.

Hosted Actions exercises real MCP tools/call via the existing ASGI app,
including exact, lexical, no-hit, grouped, coverage-ranked and partial
catalog search, and graph-context parity with the recovered full SQLite
projection. The compact graph fixture uses the same Layerbase intake
and remote frontier adapter on the disposable PostgreSQL service.
Kusto unavailability is also explicit and preserves lexical hits.
This is not a live Layerbase/Kusto/Neon test or runtime deployment.

## Protected Preview configuration (not enabled by default)

The reader and canonical scorer are in the existing exact-code-verified
serving inventory (`research/stateless-serving/pg_reader/`). The
materializer is not packaged into the request runtime. The existing
`stage_preview.py --journal` includes the locked PostgreSQL driver; for a
reader-only build use `--postgres`.

Operator configuration, scoped to a protected deployment:
`REPO_SEARCH_LEXICAL_BACKEND=postgres`,
`REPO_SEARCH_POSTGRES_READ_DSN` (independently authorized restricted
Neon login). The prior deployment-local
`REPO_SEARCH_POSTGRES_GENERATIONS` map was a pilot-only configuration and
is rejected by this runtime. In the hosted Layerbase profile each request
uses one fresh accepted catalog and lazily discovers readable VERIFIED
generation receipts on the configured shard (maximum 256 schemas, two
bounded queries under read-only repeatable read). The manifest hash,
full schema identity, artifact and split pin must match. Duplicate
matching generations block only that source; a corrupt inventory or failed
discovery fails explicitly, never falling back to an old snapshot.
One immutable routing snapshot is shared by all search workers and context
calls in that request. A data-only addition or selected revision change
requires no redeploy, secret or grant beyond the loader's existing atomic
receipt and reader grant. A new physical shard remains an infrastructure
operation. The fixed-catalog packaged graph experiment does not claim
automatic Git catalog refresh.
This first runtime profile is one physical shard; missing accepted
generations report explicit partial coverage. TLS verify-full is
mandatory, request parameters never choose the endpoint or credentials,
and the existing Layerbase and Kusto graph routes are unchanged.
Without explicit selection, Turso remains the default. Do not configure
an owner credential or enable the route before live scoped reader and
generation admission are independently qualified.

## Direct hosted materialization (shard 01 pilot)

`postgres-materialize.yml` is manual-dispatch, main-only and serialized.
The versioned first-shard plan admits 34 assigned corpora, including
Bignum, Zeta23, digamma and Mathlib. Dispatch an assigned source ID or
`shard-01` to process the entire assignment with a one-at-a-time matrix.
Every job independently recovers the accepted projection; receipts are
keyed by run, attempt and source. Failures do not hide other outcomes.
Before a new import, reserve five times the rebuilt SQLite projection
size against observed database size and a 700 MiB working ceiling.
This is a conservative estimate, not a hard Neon storage guarantee;
the provider limit still applies. Existing generations remain read-only
and do not consume a new reservation. The accepted catalog and exact
split pin remain the source of truth. No live credentials are passed to PR CI.
The protected environment `neon-materialize-01` provides
`REPO_SEARCH_POSTGRES_LOAD_DSN` only to the direct SQL step. The loader
requires the fixed nonpooled endpoint, database, non-admin SQL login and
verified TLS. No CLI, management API, guest file transfer or broker is
needed in the data path. Existing generations are independently verified
in a read-only transaction and never rewritten. New generations reuse
the transactional materializer and are checked in a new connection.
Retry is bounded to three attempts for the explicit transient SQLSTATE
allowlist after successful absence reconciliation. A failed readback,
permission error, unclassified transport error or integrity mismatch is
terminal; do not infer absent state. Receipt includes Git revision and
Actions run/attempt; no connection details. Newly created verified schemas grant USAGE and SELECT on the six known
tables to the dedicated reader inside the same transaction. Existing
generations are not modified; no catalog activation is performed. Before
enabling new imports, independently verify that the fixed reader exists,
has no administrative or database CREATE privilege, inherits no unintended
roles, and has no unintended effective members. Existing-generation verification
alone does not establish that prerequisite. New
schemas are owned by the loader, whose database
CREATE privilege is not prefix-restricted. Pilot routing is not yet a
capacity plan for all accepted corpora.

## Multiple reader shards (#401)

The operator may configure additional physical shards with
`REPO_SEARCH_POSTGRES_READ_DSN_02` through `_16`. The original
unsuffixed setting is shard 01. The client API and accepted catalog
remain unchanged. A request discovers each shard's verified receipts
concurrently (up to four inventory workers), then fixes the unique
source-to-generation-and-shard mapping. Duplicate source matches,
including identical generations on different shards, are rejected
for the affected source. An unavailable inventory fails the request
closed because global uniqueness cannot be established; this is an
explicit availability tradeoff, not automatic failover. Single-shard
configuration retains the existing path. New generations in any
configured shard require no deployment or per-corpus credential.
Adding a physical shard remains an operator configuration operation.

## Published placement candidate (#401)

The multi-DSN discovery pilot requires every configured shard to answer
before global uniqueness can be established. The Session Search donor
instead publishes one authoritative route per accepted generation.
The transport-neutral published-route candidate binds source ID,
artifact identity, split pin, generation hash and opaque shard ID in
an immutable request snapshot. Duplicate source entries are invalid;
stale or absent entries are unavailable. The selected storage adapter
must still verify the generation receipt against the accepted corpus.
A failed selected shard no longer makes an unrelated healthy source
unavailable.

This is a candidate seam, not a new live authority or deployment.
The operator still needs a reviewed publication mechanism tied to
independent materialization acceptance, and an automatically managed
read transport that does not require user enrollment per physical
shard. Do not put database URLs or management credentials in the
public route document. Do not publish a route from a planning estimate.
The existing hosted canary checks healthy and degraded coverage
using two isolated PostgreSQL databases with injected connection failure.
The current production single-shard path is unchanged.

## Single-DSN FDW gateway qualification (#401)

The hosted canary uses one PostgreSQL service with two fixture databases. The
gateway database imports the second database through `postgres_fdw`; this
qualifies a single configured gateway DSN and cross-database behavior, not a
real cross-project network topology. The remote schema is imported as foreign
tables, the gateway read role gets only SELECT/USAGE, and a distinct remote
login is read-only.

The canary requires a source-scoped positive **remote hit** from the Digamma
database using its exact declaration ID. That exact-match witness does not
exercise the ranked scorer. Separately, `ExPLAIN VERBOSE` records the ranked
Query plan, whether remote SQL was observed, and whether every observed postings
statement carried a remote `WHERE` predicate. Those plan observations are
diagnostic evidence only: query-plan efficiency is not yet a qualified
accoptance invariant, so this candidate must not be described as proving
predicate pushdown.

This is a research qualification, not a production migration. The existing
Vercel DSN, current direct reader, and live MCP remain unchanged. Production
adoption still requires a reviewed idempotent installer for the FDW server,
fixed remote reader role, foreign generation schema and published-route
catalog, plus independent Neon readback. The intended steady state is one
gateway DSN in Vercel; a single organization-scoped Neon API key in GitHub
Actions resolves fixed-role connection URIs on demand. No per-shard Vercel
environment variable or manual MCP credential registration is intended.

## One control-plane credential for all Neon shards (#401)

The hosted materializer derives the physical shard from versioned Git placement.
It does not accept a caller-supplied project, branch, host, database or role.
A single organization-scoped `NEON_API_KEY`, held only by the protected
`neon-control-plane` GitHub environment, calls Neon `GET
/projects/{project_id}/connection_uri` for the Git-owned project/branch and the
fixed `repo_search_loader` role. The returned URI is independently checked
against the expected host/database/role, written once to a runner-local regular
file with mode `0600`, consumed and unlinked by the loader, and never written to
GitHub secrets, artifacts, Vercel, or the public route catalog. The SQL step does
not receive the management API key.

This removes per-shard loader DSN enrollment. Adding a corpus already assigned
to a configured shard is a data operation; adding a new physical shard remains
a reviewed Git placement/infrastructure operation. No organization API key is
created by repository code. The key must be provisioned once through the Neon
admin boundary and stored in the protected environment before the live workflow
can use this path.

## Automatic FDW gateway publication (#401)

After every successful remote-shard materialization/verification, the protected
`neon-control-plane` job resolves two ephemeral fixed-role URIs with the single
organization key: shard 01 `repo_search_loader` and the selected shard
`repo_search_reader`. The management key is not passed to the SQL publication
step and neither URI is persisted as a GitHub/Vercel secret.

The gateway database owner performs a one-time `postgres_fdw` extension bootstrap. Gateway publication then uses an ephemeral fixed-role `repo_search_owner` URI resolved from the same organization key; ordinary corpus materialization remains on `repo_search_loader`. The owner installs one foreign server per remote physical shard. For
each accepted verified generation, only the data tables (`meta`, `nodes`,
`sources`, `postings`, `lengths`) are imported as foreign tables under the exact
content-addressed generation schema. A small local `generation_receipt` table is
written from the independently validated remote receipt. This is deliberate:
the existing production `discover_generation_pins` path sees only local receipt
tables, so no MCP redeploy or extra reader DSN is required, and unrelated remote
shards are not inventoried on every query.

Publication is idempotent and fails closed on a pre-existing schema/server with
a different shape or target. The gateway reader receives only USAGE/SELECT. The
remote reader must have neither database CREATE nor `neon_superuser` membership.
The hosted canary performs publication while `SET ROLE repo_search_owner` with
database CREATE plus FDW USAGE, then verifies the current `discovered_reader`, a positive
remote hit, and the local-receipt/foreign-data-table layout. Query-plan pushdown
remains diagnostic evidence rather than a qualified performance invariant.

## Ordered block readback (#461)

The materializer and independent fresh post-commit verifier use
`ordered-sha256-block-v1` instead of streaming all tables back to the client.
The immutable manifest, generation identity, schema layout and search oracle
are unchanged; the operation receipt names the verification profile. Each
checked-in table layout binds exact ordered columns and built-in PostgreSQL
type OIDs. Values are framed as N for null or V + UTF-8 byte length + colon +
value bytes; canonical row SHA-256 digests are concatenated in fixed primary
key order in blocks of 4096 and hashed again. Exact block ordinals, row counts
and hashes must match the independently parsed, manifest-pinned stage.
The expected CSV exporter rejects the literal null marker and NUL text.
Digest/schema mismatch fails closed; no automatic fallback to full COPY.
The original streaming CSV oracle remains a separate disposable-fixture test.
This changes the readback evidence method, not the generation schema or
reader permissions. The old manifest is not relabeled or rewritten.

Hosted Poincare qualification 48641072850 (exact 402e940, artifact
16453818319) independently matched the same accepted compact generation
with 6,301,052 postings: 379,999,635 external TX bytes in 13.115725s for
CSV versus 146,315 bytes in 31.082325s for block hashes (1583 blocks).
Counters are isolated service interface bytes, not billed Neon transfer.
Synthetic 1,048,640-posting qualification additionally rejected null/empty,
column type and array-order mutations with rollback. Hosted measurements do
not establish latency or compute-unit cost on the smaller managed instance.
The full Poincare pilot is manually dispatched only; the normal CI compares
against the exact CSV oracle on smaller fixtures and exercises the actual
transactional import, replay, independent verifier and scorer.
No live load, production topology change, or billing upgrade is implied by
this code change; quota admission and serving egress remain separate gates.
