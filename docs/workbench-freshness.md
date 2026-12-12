# Installed CLI freshness and update boundary (#374)

The workbench launcher and the hosted MCP are distinct runtime surfaces.
A current catalog in one does not prove a current code revision in the
other. A Git checkout's existence does not establish that the launcher uses
it. This runbook is for the existing authorized local profile, not remote
MCP deployment or a change to corpus acceptance authority.

```mermaid
flowchart TD
    A["Actual installed launcher: query startup"] --> B["Explicit query freshness"]
    B --> C{"Revision and selected catalog match canonical main?"}
    C -->|CURRENT| D["Task-relevant live lexical / graph / context checks"]
    C -->|STALE| E["Operator verifies exact reviewed main and idle clean checkout"]
    C -->|UNKNOWN| F["Diagnose unavailable reference or checkout"]
    E --> G["Explicit detached checkout promotion; retain previous revision"]
    G --> B
    D --> H["Record runtime revision, catalog digest and result coverage"]
    F --> B
```

## Observe — one consumer route

On the governed exe.dev workbench, the sole current-main consumer entry
point is `"$HOME/.local/bin/repo-search"`. Before starting or resuming an
extended query batch, verify that exact executable and use it for all
queries in the batch:

```sh
"$HOME/.local/bin/repo-search" query freshness
"$HOME/.local/bin/repo-search" query startup
```

Require exit zero and CURRENT before task queries. Record revision and
catalog digest; recheck after observed main/catalog changes. Never select
`./tools/repo-search` in an arbitrary checkout as a replacement consumer
route. Development and historical replay may use their own explicit pins;
those results are not current-main consumer evidence. A failed preflight
is route drift/unavailability, not a mathematical miss. Preserve healthy
MCP evidence and reconcile the canonical launcher through the operator
procedure below; do not reset or delete other worktrees.

Startup observes the executing source checkout locally, including ordinary
Git cleanliness. It still reports availability and remote freshness as
NOT_CHECKED. Freshness contacts only the fixed canonical GitHub repository
for its main ref; it compares the selected catalog's normalized digest to
the catalog at that exact commit in the local Git object store. The check
does not fetch objects, change refs, update code or connect to research
backends. A remote head whose object is absent locally is not a successful
catalog verification. CURRENT exits zero, STALE or UNKNOWN nonzero. An
invalid selected catalog retains the existing structured catalog error.
The point-in-time comparison is not a guarantee of remote health or an
attestation against a hostile local Git configuration or concurrent writers.

## Explicit operator promotion

1. Reconcile the canonical development checkout against the remote main;
   inspect the exact accepted revision, relevant QA/review gates and scope.
2. Identify the installed launcher's target. Confirm the workbench is idle,
   no local gateway is serving from it, and its tracked/untracked state is
   clean. Stop/restart the local gateway through its owner if needed.
   Preserve the old revision as a rollback target. Do not force a checkout
   or remove unrelated files. Ignored caches are not automatically deleted.
3. On the existing exe.dev workbench, advance the installed detached
   checkout to the exact accepted Git commit using the shared Git object
   store (fetch in the canonical development checkout if needed). Verify
   the target's HEAD and status. Do not change the launcher profile,
   accepted catalog selection, credentials or hosted aliases as a side effect.
4. Run the actual installed launcher, not a development checkout:
   `"$HOME/.local/bin/repo-search" query freshness`. Require CURRENT, then inspect one
   task-relevant live lexical query, Kusto reachability, and local DuckDB
   source context on accepted identities, including coverage and omissions.
   Record the old/new revisions, catalog digest and actual results in #374
   or the covering operational issue. A subsequent main merge can make this
   observation stale; recheck before current-main comparisons.
5. Restart any local gateway on the new verified revision. The normal
   gateway entrypoint rejects results if its pinned launcher revision is no
   longer observed clean and unchanged before/after a query. This detects
   persistent drift; it is not a concurrent-update lock. If any verification
   fails, preserve the failure evidence and reconcile explicitly. Do not
   silently return a different checkout's evidence.

No query automatically installs or upgrades code. This contract does not
replace #341 hosted catalog freshness and per-request identity qualification.

## PostgreSQL workbench profile (#374, December 10)

A CURRENT revision is not data-plane health. After the #401 migration the
old workbench still selected Turso and reported 0/56. Select
`REPO_SEARCH_LEXICAL_BACKEND=postgres` in the installed local launcher.
Keep Kusto and local DuckDB unchanged; the CLI uses the same generation-
pinned PostgreSQL reader as the cloud MCP for lexical search and source
lookup, including discover, typed graph/context, path/evidence and overlap.
Legacy unconfigured checkout use remains Turso; no automatic fallback.

Use the existing lock `research/portable-journal/uv.lock` with Python 3.12
and a workbench-owned environment, provisioned once with
`UV_PROJECT_ENVIRONMENT=... uv sync --project research/portable-journal --python 3.12 --locked --no-build`.
Set `REPO_SEARCH_PYTHON` to that environment's interpreter in the installed
launcher. Do not install dependencies during queries. For the existing
governed exe.dev operator, `REPO_SEARCH_NEON_CLI_PROFILE=theseus-monitoring-admin`
selects the previously enrolled Neon OAuth profile. Only the fixed gateway
reader role/database/branch in shard_plan is resolved using a GET per
command; the URI stays in process memory, no new credential or credential
transfer from Vercel. This is a local operator profile, not a production
management credential. An explicit existing reader DSN may instead be
supplied by the operator. Incorrect profile/role/host fails closed.

On the existing GCE host, select `REPO_SEARCH_POSTGRES_PROFILE=gce-local`
along with `REPO_SEARCH_LEXICAL_BACKEND=postgres`. Run the same CLI under
the existing `repo_search_reader` OS identity with the locked runtime.
This selects the fixed local Unix socket and read role, without Neon OAuth,
network database credentials or a new listener. Do not mix this profile with
PG environment overrides or Neon DSN/profile settings. This profile is for
execution on GCE itself; it does not remotely redirect an installed CLI
on another machine. External transport, broad-query capacity and graph
configuration require independent qualification before cutover.


Require actual installed broad search coverage, scoped discover with Kusto,
local DuckDB deps/context and Poincare, plus cloud control at identical
catalog digest. Startup/capabilities show selected lexical backend; freshness
still reports availability NOT_CHECKED. Lexical retry count and capture
status are explicit; direct CLI has no automatically persisted remote
journal/Tempo receipt. Context omissions from the accepted graph boundary
remain visible and must not be relabeled as transport failures. New
workbench backend enrollment requires deliberate operator promotion; normal
revision updates do not alter the profile.

## Remote GCE workbench enrollment (#465)

The existing protected MCP uses the GCE catalog route. For the existing
exe.dev CLI, reuse the same HTTPS search and exact lookup adapter. The
operator enrolls a separate random 32-byte reader token in GNOME Secret
Service under `app=theseus, credential=repo-search-gce-cli`. Never export the
Vercel Sensitive variable or store the token in source, shell arguments,
logs or a plaintext launcher. Only its SHA-256 digest is configured in the
existing GCE reader environment as `REPO_SEARCH_RESERVE_CLI_TOKEN_SHA256`;
it admits the two v2 read-only routes, not v1. The existing MCP token and
authorization are unchanged. Removing this digest revokes the CLI token.

Prepare a dedicated workbench Python 3.12 environment using the existing
hashed `gateway/requirements.lock` and
`research/portable-journal/requirements.lock`; no dependency install occurs
at query time. Preserve the previous launcher, revision and environment
for rollback. In the installed launcher select:

    export REPO_SEARCH_LEXICAL_BACKEND=postgres
    export REPO_SEARCH_POSTGRES_PROFILE=gce-https
    unset REPO_SEARCH_NEON_CLI_PROFILE
    REPO_SEARCH_RESERVE_TOKEN=$(secret-tool lookup app theseus credential repo-search-gce-cli) || exit 1
    test -n "$REPO_SEARCH_RESERVE_TOKEN" || exit 1
    export REPO_SEARCH_RESERVE_TOKEN

Set `REPO_SEARCH_PYTHON` to the prepared environment, retain the canonical
checkout and Kusto settings. On the governed exe.dev workbench select
`REPO_SEARCH_GRAPH_BACKEND=layerbase` to reuse the existing fixed,
identity-checked compact graph projection instead of cold local reconstruction.
The CLI uses the same bounded `RemoteGraphConnection` as hosted MCP and
the existing Layerbase database resolver; no new credential or table is
needed. The provider credential is scoped to the rebuildable graph database
but is not provider-enforced read-only; the query adapter executes only its
predeclared metadata and bounded frontier reads. Invalid profile, unavailable
graph or wrong artifact/split identity fails explicitly, without fallback.
The explicit `local-duckdb` profile (the code default) remains available for
local recovery and testing, but may be too costly on a cold large artifact.

Verify the actual launcher freshness, scoped and broad lexical coverage,
graph/context and Kusto. For Fourier, the prior cold local context was killed
at 2.4–2.6 GiB Python RSS. The same CLI context on the remote profile with an
empty graph cache completed in 11.18s, peak RSS 53528 KiB, seven chunks,
one root binding and three missing neighbor sources at depth 1 / max-edges
12 / token-budget 1000. The cache stayed empty. This is a bounded measured
witness, not a universal latency or memory guarantee. Do not equate an enrolled key with successful client acceptance.
No Neon fallback, new database listener or new service is needed.

See the [shared GCE transport](../research/stateless-serving/README.md#catalog-wide-gce-https-candidate-465).
The live MCP and CLI have independent acceptance receipts.
