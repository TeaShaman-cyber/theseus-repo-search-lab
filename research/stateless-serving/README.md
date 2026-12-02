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

### Live acceptance after cleanup

The owner revoked the automatically generated automation bypass; API readback
confirmed zero secrets and unchanged All Deployments protection. Use the
native CLI's same-project development OIDC via `env run` for the operator
test (no persistent bypass creation). The original preview reached Python
but returned HTTP 421; independent runtime logs showed Invalid Host header.
The SDK was using loopback-only transport security. The fix uses the
provider's exact `VERCEL_URL` (system variables enabled in project settings),
with DNS rebinding protection and exact Host/Origin checks retained.
Regression tests cover valid host, unexpected host/origin, missing and
invalid configuration. No client-supplied host is used to configure trust.

Fixed Preview dpl_EYjtGYSWVa3bg4LPt5mFpyVkUBpf, source
5edea58d198f9576b3e6d18afb5e0b92af95c7c1. The reproducible verifier
`verify_preview.py` targets that exact deployment and compares two known
public-corpus digests. Run from a disposable directory with the governed
CLI, supplying the absolute path to the checked verifier:
```sh
vercel env run --project prj_kga4gqAjmoGLE2FCDjnVAvLzHqro --scope semyon-s-nakama --environment development -- python3 -B /absolute/path/to/verify_preview.py
```
All nine authorized HTTP calls returned 200; six search/context/miss
comparisons exactly matched the earlier independent GitHub runner and
exe.dev receipts. First initialize 1600ms, remaining calls 60–229ms.
Independent Vercel runtime logs attest Python3.12 in fra1. This is
VERCEL_RUNTIME_VERIFIED for the two-corpus subset, not PRIVATE_MCP_VERIFIED
for ChatGPT or full federation. The OIDC operator test is not a proposed
end-user MCP authorization design. No additional backend credentials or
private journal data were deployed.

## Preview trace correlation (#162)

Source 2a44e716c17ee30206ad6fe37c1ff47cd69fcacb; protected Preview
dpl_64zgzCFwymn64zEa5CSNFnLTX8JH. Unlike the local CLI instrumentation,
the prepared runtime has no CLI subprocess stage. It measures the actual
prepared search/context operation and journal attempt with monotonic time
anchored to a wall-clock start. Three bounded protobuf spans: root request,
prepared_query, journal. Existing compact attribute allowlist and one-shot
OTLP delivery semantics reused. No raw query, source text, feedback notes,
raw errors or arbitrary metadata in the OTLP payload. No fake backend or
CLI spans. This is not yet instrumentation of every failed/raised query or
feedback action. Root duration excludes export itself; query elapsed_ms is
not end-to-end HTTP latency.

Preview response includes trace_id, request_ref, journal_status and
telemetry_status; append-only Neon record contains matching trace_id and
prepared_query_ns. The journal write duration is measured in the trace,
not patched into the immutable request record. Failed journal or export is
independent from successful search. No redirect/retry or external send when
not configured. Existing Grafana host/instance and protobuf acknowledgment
contract retained; explicit optional Preview runtime setting
REPO_SEARCH_PREVIEW_OTLP_TOKEN is not yet installed. A separate restricted
traces:write credential is required for autonomous export; do not copy the
Session Search keyring entry into another runtime without separate authority.
A successful send acknowledgement will still require independent Tempo
readback. Existing local CLI operator exporter remains unchanged.

Live operator acceptance: initialize 1901ms, synthetic missing declaration
query 748ms, exact request_get 347ms, all HTTP200. Neon independently
confirmed ref 8fed69afbd1b4c0da52cb2b0609a7241, trace
8de1ab0edb844e9f972e1c73ed974db6, exact source revision and measured
prepared_query_ns 5698754. Vercel logs independently contained the same
trace/ref and delivery NOT_CONFIGURED. This is research-only synthetic
evidence, not ranking feedback. Existing research journal entries are not
migrated into production. No Grafana write was attempted in this canary.
The checked verifier is write-bearing (one request journal record), not
a health probe. All deployments remain authenticated; no persistent bypass.
Local 8 Preview tests, 39 original MCP tests, six exact result comparisons
and restart parity PASS. Hosted QA run46913225396. No change to production.
Disposition: PREVIEW_TRACE_CORRELATION_VERIFIED / TEMPO_EXPORT_NOT_CONFIGURED.

### Live Tempo acceptance (2026-12-02)

Owner enrolled a separate token via Grafana and Vercel UI. Vercel metadata
confirms REPO_SEARCH_PREVIEW_OTLP_TOKEN is Sensitive, Preview only.
Redeployed exact trace instrumentation source 2a44e716c17ee30206ad6fe37c1ff47cd69fcacb
as protected Preview dpl_7TrznN5GbRSncPNiydWHYey6FNdg, with no bypass.
Independent gcx exact-trace readback verified all three spans for trace
a46190ffb22b4584a62dad0454d78973; Neon independently confirmed the
matching request fd770723199646b8b32f8d5a56bb06ee and revision.
Root 668.762203ms, prepared query 4.800194ms, journal 663.433155ms;
HTTP search 1458ms, initialize 2144ms, request read 240ms. The remaining
HTTP latency is not separately attributed. Synthetic evidence only.
Status TEMPO_EXPORT_VERIFIED for the two-corpus research runtime.
See #162 comment 7351280483. No new code or production promotion;
full federation, exception/feedback tracing and private ChatGPT OAuth remain open.

## Direct Turso group reader (2026-12-02)

Current accepted catalog has 46 split corpora, digest
fdf796c6bb7c8870f82d45a576ff19de6cba267c4981d6e0c4d3d27b2dcc5349.
Independent live inventory: all 46 database names equal the names derived
from the catalog, no missing or unexpected names, all in group repo-search
of organization saymondzen. Exact hostname suffix
-saymondzen.aws-eu-central-1.turso.io. The direct reader reuses the existing
Hrana request and response contract, identity/pin checks and federated
retrieval. It has no management methods, accepts only catalog-bound targets,
refuses redirects and bounds each response to 4 MiB and timeout to 5s.
No caller-supplied SQL/hostname/token is exposed by MCP.

Operator-only probe: PYTHONPATH=src:. python3 -B research/stateless-serving/probe_turso_group.py
uses the existing governed proxy to acquire a five-minute read-only group
authorization in memory, then queries the data plane directly. The observed
full search was 46/46, zero unavailable, one exact Digamma hit, 5831ms.
Single-source exact comparison with existing per-database-token route
passed, SHA256 d2a101000bb30b847284732ac9be9b043b760b7e9ac539a77195948e2d2594e5.
No database mutations or persistent credential, no secret output or transfer.
Group credentials cannot be individually revoked according to provider docs:
https://docs.turso.tech/api-reference/groups/create-token
Use bounded expiry; do not invalidate existing group tokens.

Disposition: TURSO_GROUP_DATA_PLANE_VERIFIED on workbench only.
Persistent Vercel data-plane authorization, remote full-catalog MCP,
Kusto reader and prepared graph resolver remain separate acceptance items.
The live Preview is unchanged; do not equate group data-plane proof with
hosted full federation.

## Federated MCP and prepared full-catalog graph bundle

MCP repo_search, repo_graph_search, repo_discover and repo_context reuse
the CLI's federation payload and structural expansion, canonical discovery
composition, exact Turso identity checks and SplitGraphConnection. The
prepared two-corpus tools remain explicit separate research operations.
No silent fallback to them. Missing graph provider preserves lexical hits
and returns DEGRADED; missing graph bundle is explicit UNAVAILABLE.
Federated request journals/spans identify federated-preview, not
prepared-split-preview. All new operations are bounded reads of the
retrieval plane; no arbitrary SQL, host, or credentials from MCP callers.

The graph bundle packs only existing identity-verified graph-serving-v1
files. All 46 cache receipts checked against the accepted catalog;
52,469,760 bytes raw, 7,386,609 bytes packaged including manifest.
Native DuckDB executable 61,936,648 bytes. The measured graph+binary
subtotal 69,323,257 bytes is below the prior 100MB CLI source-upload
ceiling; full staged deployment and provider acceptance remain to be tested.
Each graph is at most 16MiB, decompressed one at a time to private request
scratch, size and digest verified, removed after use. No Lean build or
network recovery in the reader. Pack requires all accepted graphs; it
fails rather than silently packaging incomplete coverage.

Operator-only probe, no private journal writes or telemetry exports:
PYTHONPATH=src:. gateway/.venv/bin/python -B research/stateless-serving/probe_federation_mcp.py
uses the existing short-lived Turso read-only group authorization and
governed Kusto workbench client. Real ASGI MCP (no public listener);
all 46 graphs unpacked and digest checked, all 46 lexical corpora queried,
zero unavailable; graph search FOUND, one seed, five dependency nodes.
First live structural federation 11283ms, repeated 6189/5342ms.
Selected corpus exact graph payload SHA256
0e8d12ad46aa022a295faab6bf494801b2e546b37fa44bd2684b6b1d009cb9ee
matched CLI (811ms then 749ms MCP). Discovery exact payload SHA256
ed6aa92f1d6fc6980d43a04b6a8bfd0850c1e782c3ba571680345b777a369c13
matched CLI at 2531ms: one context, four chunks, two omitted for
TOKEN_BUDGET, graph FOUND and overall DEGRADED. An initial assertion
incorrectly required context FOUND despite exact parity; corrected only
the acceptance assertion, not retrieval or budget. Verify all graphs'
bytes, not graph-query coverage across every corpus: the live structural
witness is one selected declaration.

Disposition FEDERATED_MCP_WORKBENCH_VERIFIED, not hosted federation.
Preview remains at its last verified two-corpus Tempo deployment.
Need deployment-time full graph package and provider-scoped Turso/Kusto
runtime authorization (no administrative workbench identity transfer),
then private ChatGPT/Hermes round trip. No new cloud resources or grants.
