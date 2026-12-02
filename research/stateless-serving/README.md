# Stateless prepared-split serving research (#123)

This experiment checks a prospective Vercel-compatible execution boundary,
not a deployed Vercel Function. Keep the existing live federation unchanged.
Heavy producer work occurs before serving. Two accepted corpora, Nikolaou
and Theseus Digamma, are reconstructed by the canonical release consumer,
split using existing projection code, verified against catalog split pins,
and bundled with native DuckDB. The runtime child is launched from the
separate package with an explicit minimal environment (no GitHub token,
Turso/Kusto/admin credentials, exe.dev proxy configuration or live journal).
It invokes the same core search and bounded graph/context code. It does not
recover data at request time.

The test drives the official pinned Python MCP server's stateless ASGI
Streamable HTTP handler, not a bespoke JSON-RPC implementation. It compares
exact hit/context/miss payloads with the full accepted local projection
reference, repeats with a fresh server and checks file digests again.
Only two source IDs are exposed. Unavailable scope is never silently
substituted. These research tools are not the complete live MCP interface.
No network listener, authentication or OAuth implementation, durable journal,
global federation, cloud export, Vercel deployment or production promotion
is performed. In-process ASGI transport tests do not attest Vercel's own
request lifecycle or network behavior.

Run from repository root with the pinned gateway environment:
```sh
(cd gateway && uv sync --locked --no-build --python 3.12)
PYTHONPATH=src:. gateway/.venv/bin/python -B research/stateless-serving/replay.py --stage /absolute/disposable/new/stage --duckdb /absolute/duckdb
```

The branch-only workflow pins and verifies the native DuckDB 1.5.5 Linux
amd64 asset. The package byte count includes code, test harness, reference
payloads, prepared projections and native binary, but excludes installed
Python dependencies and the build cache. This is not a measured Vercel
deployment bundle. Hosted receipt stores only scope and result digests.
No public or private operational data is exported.

The Poincare heavy recovery succeeded independently on GitHub Actions
(338s, ~3 GiB peak); use Codespaces/CI for heavy preparation, not Functions.
Vercel's standard Python bundle limit is 500 MB; the documented Hobby CLI
source-upload limit is 100 MB. Larger Fluid Compute bundles are available
for eligible projects but not assumed for this account. A native executable
and all graphs alone could exceed the source-upload limit; avoid requiring
all lexical snapshots in the function and use a build/prebuilt package or
direct data-plane access. Confirm the actual provider limits at deployment.

Next: validate direct data-plane reader configuration for Turso and ADX
without platform administration, an independent durable feedback store,
and a protected Vercel preview using the same acceptance tests. Never
overwrite the existing Zenodo/Observatory projects or deploy an unauthenticated
query service. No new resource or credential is needed for this experiment.

## Vercel protected research preview, 2026-12-02

Dedicated Hobby project `theseus-repo-search-preview`, Vercel Authentication
All Deployments. Source revision 5fe0982f0f265d2652a2b74f762e8d04d6754bfe
for the initial uploaded entrypoint. The stage_preview.py recipe records
the otherwise manual upload preparation. Run the existing replay first,
then stage into a new disposable directory. This is not a production server.

```sh
gateway/.venv/bin/python -B research/stateless-serving/stage_preview.py --prepared /absolute/prepared --out /absolute/upload
```

Before uploading, verify exact target project and all-deployment protection
through provider API, use a CLI dry run, and inspect the file inventory.
Never upload credential files or the private journal. Link the exact project
before using CLI commands requiring a link; do not allow implicit creation.
Use explicit `--environment preview` and independently read back the actual
deployment target. The first bare deploy on a new project unexpectedly
created a production target; it was removed and verified absent from targets.
An unlinked vercel curl created an unintended empty upload project; that
project was removed and confirmed HTTP 404. The linked vercel curl also
created a persistent automation bypass; this remains pending revocation.
Do not use implicit bypass creation as a routine test path.

Actual protected Preview dpl_GWkq8WCb2b7a6Jfq2LYA3JYrWyro reached READY.
Build logs confirm Python 3.12, requirements install, 100 source files,
successful build. Anonymous /mcp HTTP 302, All Deployments protection
confirmed. Authenticated application invocation is NOT_VERIFIED: operator
access attempt failed and subsequent credential cleanup/readback call was
blocked. Do not equate READY or anonymous denial with functional parity.
No private feedback or backend operator credentials deployed. Only the
two public research corpora are available. See issue #123 for lifecycle
and cleanup evidence. No production promotion or broad auth expansion
is authorized by this experiment.

## Data-plane reader boundary (source experiment)

The branch adds `search_reader_catalog`, accepting a trusted reader factory
rather than the Turso platform client. Both routes reuse the same artifact
identity and split receipt checks, retrieval, bounded fanout and merge.
An unconfigured reader is explicit unavailable coverage, not an empty
successful query. `ReadConnection` requires only a query-rows interface.
`KustoQueryClient` separates the existing ADX query/response contract from
the workbench's `az-owner` acquisition path; the latter remains available
through `KustoClient`. This does not provision reader roles, exchange real
tokens, harden external HTTP transport or configure the deployed Preview.
Provider-enforced read-only rights, target-bound credential delivery,
rotation, redirect policy, full live federation and the prepared graph
resolver must be qualified before wiring the private MCP to these clients.
Tests use synthetic authorization and local SQLite/fake protocol responses.
