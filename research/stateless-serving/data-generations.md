# Data generations, not server deployments (#341)

Status (2026-12-05): protected private MCP graph migration and two data-only
catalog transitions verified. The historical design and pilot chronology below
are retained as evidence, not current deployment instructions.

## Current serving and intake contract

- Selected catalog: 48 entries, digest `8dcbcac00360572f1324b88cc3fcf6ca939ba86d229902896342c90a939142f0` at 2c438b6. The deployed CLI revision remains 0f36fa1.
- Hosted context: real Turso reader + Layerbase compact graph triples; Kusto
  serves analytical operations. Local CLI graph context remains DuckDB.
  MotherDuck retains independently verified graph copies. No silent fallback.
- The canonical public GitHub catalog is fetched once per HTTP request; graph
  identity and split pin are verified for that selection. Previous generations
  remain available for rollback. Selected immutable releases retain authority.
- Actual native MCP transitions: #357 Lentil first observed +322 s after merge;
  #361 Veil/CLRS first observed +12.928 s. No server redeploy, alias or permission
  change. These measurements do not guarantee bounded freshness. A data-only
  new-member transition is still to be qualified under #341.
- Owner-authorized isolated public graph database uses a write-capable
  database credential, not a management API key. Reader-only server authority
  and independent rotation are still under provider collaboration #354/#355.
- For candidate intake: independently verify immutable release, prepare split
  and local serving graph, materialize exact Turso, Layerbase, MotherDuck and
  Kusto candidate projections under recorded ownership, verify all rows and
  live coverage, then use the existing selection PR gate. The documented
  Layerbase operator command below verifies an already-selected catalog;
  candidate generation intake must use the explicitly verified candidate
  catalog/operator path. Do not select first merely to satisfy that CLI.
- Three lexical-only refreshes completed (#349), all typed graph rows retained.
  Use the finite reviewed packaging profiles in the
  [producer runbook](../../docs/producer-efficiency.md), not a broad bypass of
  producer acceptance. New source or graph changes still need normal producer
  qualification. Preserve old release recovery; no compilation at query time.

References: [#341](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/341),
[#349](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/349),
[#361](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/pull/361),
[#354](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/354).

## Historical observed failure (before migration)

The real ChatGPT MCP searched 46 corpora while canonical main contained 48.
Lentil and Veil were accepted and verified through native queries but their MCP
calls failed. The preview stages catalog and graph bytes inside the deployment.
The current reader binds that catalog when the process starts.

## Invariant and migration

One request uses one validated catalog and its graph manifest. Graph objects
are immutable and addressed by their uncompressed SHA-256; a graph must match
the selected artifact identity, split projection pin, size and digest.
Turso and Kusto retain their existing query responsibilities. No caller chooses
a storage path or supplies credentials. The Git catalog and accepted immutable
artifacts retain their authority. Graph serving objects remain disposable
derivatives. No Lean compilation or full-corpus normalization in a request.

1. Extract the graph metadata/byte-delivery seam without changing the existing
   packaged runtime. The local adapter remains supported. Construct federation
   from a complete validated generation before executing a query.
2. Qualify external read-only delivery using existing infrastructure. Preferred
   candidate: a single versioned serving-generation document derived from the
   canonical catalog, referencing immutable content-addressed graph objects.
   Publish graph objects before the Git change exposing their generation.
   The generation document must match the accepted catalog in CI. Existing
   immutable accepted releases cannot be edited; qualify separately stored
   serving derivatives and retention before publishing any. Compare actual
   request latency, storage and operational limits before choosing the transport.
3. Bind a generation at the tool-call boundary, with a measured bounded refresh
   interval; no refresh between discovery and context within the same request.
   A failed or invalid refresh must not silently report the old catalog as
   current. Preserve structured unavailable/integrity errors and generation
   digest. Keep initialization and tool discovery independent of data availability.
4. Verify a protected candidate against old and new exact corpus witnesses,
   cold/warm latency, incomplete generation, corruption, missing blob, timeout,
   restart and concurrent transition. Only then consider separately authorized
   live activation. The final gate is two real ChatGPT MCP observations across
   a data-only change with identical server revision, URL and authorization.

The first offline experiment uses the existing HTTP MCP app and actual SQLite
retrieval over synthetic corpus projections with a local data-plane adapter.
It moves from one to two accepted entries without changing the HTTP entrypoint.
Separate graph tests cover overlapping snapshots, a changed manifest,
incomplete roster, corrupted bytes and unavailable blob delivery. These are
not measurements of a deployed refresh mechanism or proof of live availability.

## Historical hosted compact graph pilot (2026-12-04)

Layerbase Free pilot `repo-search-graphs` holds the verified Lentil and Veil
node/edge/metadata triples, named by accepted source/identity/split pin. Exact
row parity was checked twice (9438 nodes, 53400 edges combined). DuckDB v1.5.6
is reached through Duckgres PGWire; native psql verified TLS with verify-full.
No existing accepted backend was replaced.

The remote graph connection uses the same bounded frontier SQL contract as
local DuckDB. Only the graph frontier is translated to compact-table joins;
lexical metadata and source chunks stay in Turso. Table names derive from
the accepted artifact and pin; the supplied transport binds parameters,
and the graph connection verifies the remote identity before its first
frontier. This is not a substitute for provider-enforced read-only authority.
There is no production transport configuration in this increment.

Operator replay used the actual HTTP MCP app, verified Turso database readers
and a real Layerbase PGWire connection with existing locked psycopg 3.2.13
from portable-journal. No local graph was opened on the remote path.
The local reference and remote response dictionaries were equal for
`repo_context` Lentil.IsSafety.iff_bad_prefix (DEGRADED, 16 edges) and
Veil.Liveness.enabled_bridging (FOUND, 3 edges). One measured end-to-end remote
call each took 7441 and 1860 ms respectively, not a latency distribution or
a controlled wake benchmark. Local and remote failures remain explicit;
no silent transport fallback.

Layerbase's documented database-scoped HTTP keys permit writes. Upstream
Duckgres supports a project-reader mode, but its availability in Layerbase
Cloud is not established. The operator credential remains confined to the
governed pilot. Do not copy it into Vercel, change the live alias or claim
production readiness. A provider-enforced reader grant and an independently
qualified catalog refresh path remain necessary. #341 retains the receipts.

## Historical explicit Layerbase runtime qualification (2026-12-04)

Owner decision: provider-enforced read-only is desirable but not a blocker
for this isolated, rebuildable public graph database. Do not copy the
personal Layerbase management API key into the application. The database
credential is write-capable; bounded reads in the app do not remove that
authority. No Session Search or private research data in this database.
Canonical Git acceptance and verified immutable releases remain authoritative.

For a **future protected pilot**, reuse the existing verified replay and
stage_preview.py --journal (which includes the locked psycopg/certifi
driver), without --graphs-cache. The small legacy portable canary bundle
remains; no per-corpus graph bundle is needed for hosted federation.
Set REPO_SEARCH_GRAPH_BACKEND=layerbase and REPO_SEARCH_LAYERBASE_DSN to
the selected database's pooled connection string as a server-only Secret.
Existing Turso reader and Kusto workload configuration are unchanged.
Missing/invalid configuration and catalog fetch errors fail explicitly;
there is no silent fallback to a previous catalog or bundled federation.
The fixed canonical public GitHub URL is read once per HTTP request,
validated by the shared strict catalog parser, and held for that request.
Provider/CDN freshness latency is not independently bounded; this does not
claim linearizable reads of main. The pooled URI may include application_name;
driver connection settings are explicitly selected rather than blindly
forwarding URI options. TLS verify-full, existing locked psycopg 3.2.13,
bounded frontier parameters, closed connection after context operation.
No additional service or long-lived local pool. Missing remote corpus
projections remain unavailable, not proof of no matching edges.

Actual local preview entrypoint test: canonical GitHub catalog 48 entries,
digest a917881ba314f6ebda1211923d7e6fb0abf2dfea3791b0ffa871668e98782027
equals current local main catalog. Real short-lived Turso read-only group
credential plus real Layerbase pooled PGWire connection with certifi.
Both repo_context payloads equal local DuckDB references: Lentil
DEGRADED/16 edges/2735ms, Veil FOUND/3 edges/1760ms. Legacy canary Bundle
was mocked because this was a local runtime test, not a staged Vercel build.
Only two graph corpora are loaded; full fleet intake, protected staging,
deployment, latency distribution and credential rotation are not yet qualified.
Support questions: native DuckDB read-only role/credential, pool behavior,
and integration secret/branch mapping semantics.
Official docs: https://layerbase.com/docs/cloud/serverless-edge ,
https://layerbase.com/docs/integrations/vercel ,
https://vercel.com/docs/environment-variables .

## Repeatable operator intake

At initial full-fleet intake (2026-12-04), the isolated graph database held all
48 accepted corpora (293127 nodes, 3719222 edges, 144 tables). Subsequent
qualified generations are published beside prior tables; these are historical
initial inventory counts, not a current physical table count. For selected
catalog verification
on the governed exe.dev workbench, use the existing locked portable-journal
Python environment (Python 3.12, psycopg 3.2.13, certifi) from the repo root:

```sh
PYTHONPATH=.:src:research/stateless-serving /path/to/locked-python -B research/stateless-serving/layerbase_intake.py lentil
```

The command defaults to verification. Explicit `--apply` creates absent
complete triples only. Prepare the accepted graph using the existing
verified graph-cache pipeline first. The command checks the local
accepted catalog against the canonical public GitHub catalog and validates
the graph-cache receipt, identity, pin and file digest before contacting
the fixed isolated database via the existing exe.dev operator proxy.
COPY uses the verified compact graph tables; all rows and the metadata
singleton are compared before commit and again on a new connection.
Existing complete triples are verified, never replaced; partial or
ambiguous inventories fail closed. No auto-repair, retirement, resource
creation or deployment. Run one operator batch at a time. A failed
post-commit verification is not a rollback claim; reconcile inventory
and rerun verification before any further mutation. No credentials in
receipts or stdout.

Eight offline contract tests and live verification-only replay of Annals
Challenge Marton, Lentil and Veil passed. This increment does not wire
automatic corpus promotion or change the deployed server.
