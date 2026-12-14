# Stateless prepared-split serving research (#123)

> **Current status (2026-12-05):** the protected private MCP uses Turso and
> Layerbase with a request-scoped GitHub catalog (48 selected entries); Kusto
> remains the analytical route. Two data-only refreshes were verified without
> redeployment. See [current generation contract](data-generations.md).
> The dated experiments below are historical receipts (including the 46-corpus
> bundled deployment); they are not current inventory or deployment guidance.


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
then stage into a new disposable directory. Replay records the exact clean
Git revision and SHA-256 inventory of tracked runtime code. Staging requires
that revision and matching receipt, source and prepared code bytes; older
receipts must be regenerated, not relabeled. Hosted CI stages the reviewed
head and verifies the journal revision without deployment.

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

## Full catalog protected Preview acceptance (2026-12-02)

Stage with the existing replay plus stage_preview.py --journal
--graphs-cache pointing to the verified graph-serving cache. All 46
archives and the exact accepted catalog are included. Source 71935ecca23183d8cf6ffd3a58bd2cd0df1272ce,
172 files / 72,498,927 bytes in Vercel dry upload; actual Preview
dpl_5iMYZv5JwT1FWwfGBmPgwGper8TL READY. No platform credentials,
private source journal, production target or bypass. Existing Neon and
Tempo settings unchanged. Newly issued group repo-search read-only token
with 2h expiry enrolled using normal Vercel CLI Secret / Preview only.
No token output, persistent management key or indefinite group token.
Group tokens cannot be revoked individually; do not invalidate the
group. This is a bounded acceptance credential, not permanent enrollment.

Six authenticated MCP HTTP200 calls: full lexical search 46/46, zero
unavailable, exact Digamma witness found, HTTP5793ms; non-canary Marton
context FOUND with two chunks, HTTP1589ms. Kusto unconfigured explicitly
DEGRADED / lexical FOUND / graph UNAVAILABLE, HTTP378ms.
Independent Neon readback verified all three request refs and source;
Tempo readback verified search and context trace IDs
777c25011a4e4aba8fff85a27cc1b381 and f53a4b985aa54f028447bbd8eb609dfc.
Full lexical request d83fad4061eb442aaca02b934589e91c, measured query
3445303513ns, root 5011761717ns, journal 1565899079ns.
Third trace 0ede2c8d4c2b4641bb6d5f9f43073372 was absent from Tempo:
compact trace operation allowlist lacked graph-search. RED regression
then GREEN; no transport or credential change.

Fixed source ba9339a968eaaa2397ee87b4faa44be567870710; 24 Preview and
39 gateway tests PASS, independent CI46929597868 all three jobs SUCCESS.
172 files / 72,499,900 bytes, Preview dpl_ASZzbfck9cfiCY4VBT1ehoEekJ1q
READY. Four HTTP200 calls, graph-search DEGRADED and lexical FOUND,
journal RECORDED, telemetry acknowledged. Independent Tempo readback
d6aa20069cf94d73badba0d49c41e29b all three spans; independent Neon
record b23d1988a98f42dea61eddd301a80539 exact revision, same trace.
Historical verifiers verify_full_preview.py and verify_graph_trace_preview.py
are synthetic write-bearing procedures, not recurring health probes.
The full lexical and non-canary context witnesses were on the preceding
source; the sole fix changes the trace allowlist, not retrieval.

Azure Entra app list through governed az-owner returned insufficient
privileges. Subscription identity list empty; existing resource groups
belong to Session Search. Vercel Team OIDC enabled. A dedicated
Azure federated workload identity with database Viewer only remains
a candidate; no directory permission escalation or identity creation.
Current disposition HOSTED_FULL_LEXICAL_AND_CONTEXT_VERIFIED with
bounded reader expiry, KUSTO_RUNTIME_NOT_CONFIGURED. ChatGPT/Hermes
private OAuth round trip and durable Turso credential lifecycle remain
open. No claim of full hosted structural federation. All records from
these tests are synthetic acceptance evidence, not genuine feedback.

### Reader authorization failure contract

The group reader maps HTTP 401/403 to UNAVAILABLE_TURSO_AUTH, including
when a bounded credential has expired or been denied. The HTTP status alone
cannot distinguish expiry from another authorization rejection. HTTP 429/503
remain TURSO_HTTP_ERROR; no retry, secret refresh or fallback is attempted.
The #162 transport diagnostic extension retains these codes and adds bounded
observations to failed lexical corpus rows; see [transport diagnostics](../../docs/transport-diagnostics.md).
A failed corpus stays explicitly unavailable in the federation result, not a
zero-hit corpus. Synthetic HTTP boundary regression reproduced both failures
before the fix; all six reader tests and DEV_CHECK (923 tests) passed.
This source change does not enroll a credential or update the hosted Preview.

### Live expiry and renewal qualification (2026-12-02)

Operator-only: from repository root run
`PYTHONPATH=src:. python3 -B research/stateless-serving/probe_turso_expiry.py`.
Uses the existing governed proxy, one 10s read-only group token and one
5m read-only group token; no persistent credentials, no writes to corpus,
no Preview or ACL changes. The first ad-hoc live witness confirmed expiry;
the checked-in procedure then verified before/after/renewal coverage
1/0/1, hits 1/0/1, exact restored payload parity, explicit
UNAVAILABLE_TURSO_AUTH while expired. JWT expiry is used only to schedule
the bounded test, not to authenticate or infer permissions.
Initial script invocation omitted the repository root in PYTHONPATH and
failed before issuance; corrected invocation above passed.

Provider lifecycle boundaries:
- https://docs.turso.tech/api-reference/authentication distinguishes
  Platform API scopes from SQL-engine credentials. The read-only preset
  cannot mint SQL tokens; group:mint-token does not document a restriction
  to minting read-only SQL tokens. Do not put that authority in the reader.
- https://docs.turso.tech/api-reference/groups/create-token documents
  additive issuance without individual revocation. Do not rotate group
  signing keys for a reader refresh.
- https://docs.turso.tech/sdk/authorization/jwks documents external
  providers as Clerk/Auth0 only in beta; direct Vercel federation is not
  qualified and organization-wide JWKS registration is not authorized.
- https://vercel.com/docs/environment-variables/rotating-secrets confirms
  that an updated secret requires a new deployment; an older URL retains
  its old credential. Secret replacement alone cannot prove recovery.
  Do not make frequent redeployment the permanent refresh architecture
  without evaluating its operational cost. An operator-side rotation
  remains a bounded Preview option, not a durable runtime acceptance.

Kusto workbench: current governed Azure principal type servicePrincipal,
subscription Enabled, identity inventory empty; fixed ADX database
responded to print ready=1. This verifies the existing workbench path
only. Vercel OIDC documentation supports Azure federation, but neither a
dedicated database Viewer nor a deployed request-scoped exchange has
been qualified. No new identity or grant. Sources:
https://vercel.com/docs/oidc/azure and
https://learn.microsoft.com/en-us/azure/data-explorer/provision-entra-id-app.

Disposition: LIVE_EXPIRY_AND_RENEWAL_PASS on exe.dev; hosted credential
rotation and private client round trip remain open. No new paid resource.

### Request-scoped Kusto workload identity candidate (2026-12-02)

Live public cluster authentication metadata reported KustoServiceResourceId
https://kusto.kusto.windows.net and LoginEndpoint
https://login.microsoftonline.com. Use that exact resource scope, not an
assumed cluster-specific audience. Vercel documents that the function
assertion is request-scoped (x-vercel-oidc-token), not a runtime environment
variable: https://vercel.com/docs/oidc and https://vercel.com/docs/oidc/azure.
Microsoft ADX resource discovery:
https://learn.microsoft.com/en-us/kusto/api/rest/authenticate-with-msal.

The candidate runtime creates a lazy graph reader per HTTP invocation,
sharing the catalog and graph bundle but not the workload assertion.
Preview-only configuration requires a dedicated tenant/client identity.
Missing or duplicate assertions, malformed config and exchange failures
fail closed. The Entra endpoint and ADX target are fixed, exchange timeout
8s, no redirects, response bounded. Entra, not the MCP server, must verify
issuer, subject, audience and signature of the workload assertion. Vercel
deployment protection remains mandatory: this exchange does not implement
MCP caller authentication. Lexical-only and zero-seed operations need no
exchange. There is no client secret, workbench fallback or global token
cache. No configuration or role grant has been made.

Before enabling: separately approve and qualify a dedicated Preview-only
federated identity and database Viewer grant; verify issuer/subject/audience
against the actual Preview assertion, role inventory and real exchange.
Verify bounded structural parity, denied identity behavior, actual
deployment latency and token isolation. Existing ADX query client still
uses its workbench timeout; hosted latency budget is not yet qualified.
Synthetic tests verify configuration and request isolation, not cloud
identity or provider header behavior. Current Preview unchanged.

### Dedicated Preview reader role readback

The owner created the database Viewer assignment through the official Kusto
query interface. The governed workbench independently verified the assigned
role using the read-only, repository-native witness:

`PYTHONPATH=src:. python3 -B research/stateless-serving/verify_kusto_viewer.py`

Observed result: VERIFIED; exactly Database repository_search Viewer in the
database principal inventory for the managed identity. Five synthetic tests
cover positive, absent, excess-role, FQN and malformed-inventory cases.
No role mutation is performed by this witness. The earlier ChatGPT tool
rejection did not establish its cause; using a versioned witness avoids
repeated ad-hoc scripts. Hosted identity exchange remains unverified.

### Hosted workload identity acceptance (2026-12-02)

Exact deployed source a9d891e74035feecccd893f54d893a1005c1e32c.
Fresh replay: six exact canary results and restart parity PASS; accepted
catalog 46, SHA fdf796c6bb7c8870f82d45a576ff19de6cba267c4981d6e0c4d3d27b2dcc5349.
Dry upload: 179 files, 72,530,110 bytes, no .env/key/credential files
by name. Preview dpl_Cd75FSw1rdwD2h57CCnWfwjK7GHP READY; actual target
non-production, anonymous /mcp HTTP 302, all deployments protected,
zero persistent bypass entries before deployment. Dedicated identity
client/tenant config applies to this deployment only; no Azure secret.
Replaced the existing Preview-only Turso reader with a bounded 2h read-only
group credential using the governed proxy and CLI stdin, not an operator
credential or a permanent refresh design.

Synthetic protected MCP graph-search:
- Digamma-only: HTTP 200 / 3021 ms, lexical and graph FOUND, five nodes,
  zero graph failures, exact canonical CLI payload parity (excluding
  journal/trace envelope), SHA 0e8d12ad46aa022a295faab6bf494801b2e546b37fa44bd2684b6b1d009cb9ee.
  Request 48c6dbb203a843919c42df9bc265f23c,
  trace c48a13d44d4e42d9b28bdca9b285cdd2.
- All accepted corpora: HTTP 200 / 5119 ms, 46/46 lexical coverage,
  zero unavailable corpora, graph FOUND, five nodes, zero graph failures,
  exact CLI parity SHA 63fc45f6b67c00d5eb066a0f194248f9731ef3818c23eba5c5b23ed28d601647.
  Request 4cd9cb096fb34060a654099107a5ea3d,
  trace c5b7a7dd73c0478985342c335df4a4ac.

Both request summaries read back through MCP with exact deployed revision
and trace; telemetry ACCEPTED_NOT_VERIFIED, not independent Tempo readback.
The hosted graph path has no workbench fallback. Positive exchange and
actual Kusto read are qualified for these witnesses, not every graph query
or a latency SLA. Negative workload-identity acceptance and independent
telemetry readback remain outstanding. No production release; durable
Turso refresh and private ChatGPT/Hermes client acceptance remain open.

`verify_kusto_preview.py` is the exact-deployment operator witness (with
`--full` for the second probe). It writes synthetic request summaries,
not genuine feedback or a recurring health probe.

### Independent trace readback and negative OIDC control (2026-12-02)

Both hosted graph witnesses independently retrieved from Tempo using gcx:
c48a13d44d4e42d9b28bdca9b285cdd2 and c5b7a7dd73c0478985342c335df4a4ac.
Each decoded trace ID matched, with exactly three spans and both children
linked to the single request root. TEMPO_EXPORT_VERIFIED for these witnesses.

The dedicated managed identity's current federation inventory contains one
exact Preview subject. A genuine same-project Development OIDC assertion
from the official Vercel CLI was submitted once to the configured Entra
exchange endpoint. Entra denied HTTP 401 / AADSTS700213 (subject mismatch).
No access token returned to the caller, no ADX data-plane request, no role
or configuration change. Positive Preview and negative Development control
are verified; this is not exhaustive testing of every other issuer or subject.
The reproducible operator-only witness is verify_kusto_oidc_denial.py.
Durable Turso authorization and private client acceptance remain open.

### Permanent reader decision (2026-12-02)

Owner chose a non-expiring read-only Turso group SQL credential for the
protected Preview, with no paid-service expansion or automatic token broker.
Live group inventory matched all 46 accepted split database names exactly,
zero extra or missing databases. The group credential applies to all databases
in that group, including future additions; keep its membership dedicated
to public mathematical corpus indexes. Store the credential only as a
Preview-scoped Vercel secret. No platform mint authority in the serving runtime.
Turso documents expiration=never and authorization=read-only; individual
group tokens cannot be revoked separately, so incident recovery requires
coordinated group-wide invalidation and re-enrollment. Do not invalidate
existing group tokens during normal enrollment.

Key Vault candidate 448416e0738c38254d2b890d6f9a67d979d07bc9 was rejected
by the owner and retired from active source; historical tests remain in Git.
No new cloud service or grant is required. See issue #123 owner decision
and the live enrollment receipt for acceptance status.
https://docs.turso.tech/api-reference/groups/create-token

Permanent reader live acceptance: one token issued with explicit
expiration=never and authorization=read-only through the governed Turso
route. Local decoded expiry claim check passed; no token value recorded.
Vercel enrolled it as the existing Preview-only Secret, no group-wide
revocation. Simplified source 4e42a47fdb631897d9e0fe3857574fef2eaf0ba1,
923 base tests and 35 Preview tests PASS, CI 46953728034 all three jobs
SUCCESS. Fresh replay six exact witnesses and restart parity PASS.
Dry upload 181 files / 72,541,855 bytes, no credential filenames detected.
Protected deployment dpl_GWrNXMJif1RRSmoiw6H7wn8sWSy6 READY, non-production.
Full graph search HTTP 200 / 10958ms, 46/46 corpora, zero unavailable,
graph FOUND, five nodes, exact CLI parity
63fc45f6b67c00d5eb066a0f194248f9731ef3818c23eba5c5b23ed28d601647.
Request 48f2e53c67e84e278dba94d0fb328f7d, trace
38523ff0d12e44eda9814b1b9a309490. Journal receipt exact revision read back.
Independent Tempo readback verified all three linked spans. Anonymous
HTTP 302, all deployment protection enabled, zero bypass entries.
No paid service, new role or production promotion. The permanent
credential has no scheduled expiration; eventual provider revocation,
group membership drift and account quota remain operational concerns.
Private ChatGPT/Hermes client authorization remains to be qualified.

### Private ChatGPT OAuth candidate (2026-12-02)

Reuse the existing VZ experiment from theseus-arcade-lab #18 / PR #19,
source d9226b87ff0331616535c8dd3041db722893db2a. No new authorization
provider, password, database, paid feature, or change to the search plane.
The default deployment remains protected-only. Explicit Preview OAuth
mode requires two distinct fixed HTTPS Vercel aliases, a separate signing
secret, and a predefined public client chatgpt-repo-search (PKCE S256).
Resource is the exact public /mcp URL; scope repo-search:read plus optional
offline_access; redirect fixed to ChatGPT's stable callback. Token endpoint
does not require a client secret.

The platform-protected login alias MUST restrict authorization to the owner.
Verify single confirmed OWNER, no other authorized users or sharing grants,
exact aliases and platform protection before making the machine alias
reachable. Public alias exposes metadata, token exchange and bearer-gated
MCP only; all other paths fail closed. No global protection reduction.
Never point a public exception at a deployment without OAuth mode.

Owner accepted the existing VZ stateless-code limitation for this personal
experimental integration: authorization codes expire after five minutes
and are PKCE/redirect/resource bound but are not durably single-use.
Refresh tokens are signed and expire but are not durably revocable or
single-use. Do not claim full OAuth 2.1 conformance. The signing key must
remain private and stable across approved redeploys. The MCP client does
not receive database credentials. Journal tools remain within the same
authenticated private surface; read-only corpus access does not imply
all journal operations are read-only.

Local synthetic tests cover discovery, successful code/refresh exchange,
client/resource/redirect/PKCE mismatches, anonymous/malformed/duplicate
bearer denial, wrong token type, public/unknown authorization origin denial,
unknown paths, fail-closed config and real MCP initialize/tools/list.
They do not establish provider-level login enforcement or ChatGPT linking.
Live alias and client acceptance remain separate.

### Structural evidence helper (#265)

The private federation exposes one read-only operation,
`repo_structural_evidence(source_id,target,candidates,operation,...)`.
Use observed exact Lean IDs in one accepted artifact. `rank` ranks
witnessed reverse value-dependency paths to the target, `packet` adds
the target source in a reversible packet, and `select` chooses whole
witnessed paths under explicit byte/source budgets and an edges, paths,
or entrances objective. This is a deterministic reuse of accepted CLI
primitives, not a PyBot model, semantic similarity, dominators or theorem
proving. Unwitnessed candidates do not prove global absence.
Bounds: 1..32 distinct candidates (exact selection <=12), depth0..5,
edges1..500, source budget1..4000 estimated tokens, bytes1..262144.
The existing prepared graph, verified read-only source connection and
summary journal are reused. No new database or authorization is needed.

Local native-protocol witness on the accepted Nikolaou graph:
target lean:PD.Primes.Aux.missingPrime, candidate lean:PD.Primes.E',
depth2, max_edges100, source budget2000, byte budget32768, exact
selection objective edges. All three MCP calls FOUND. Rank distance1,
one ELABORATED_VALUE_DEPENDENCY edge; packet expansion exactly equals
the rank result; selected packet restores both rank and context exactly.
Canonical bytes 1166 / 2489 / 2768, elapsed 1.223 / 1.640 / 1.149s.
These are in-process MCP calls on real scoped workbench Turso and the
verified prepared DuckDB graph, not deployed ChatGPT acceptance or
controlled latency measurements. No collaboration correspondence used.

### Structural evidence helper (#265)

The private federation exposes one read-only operation,
`repo_structural_evidence(source_id,target,candidates,operation,...)`.
Use observed exact Lean IDs in one accepted artifact. `rank` ranks
witnessed reverse value-dependency paths to the target, `packet` adds
the target source in a reversible packet, and `select` chooses whole
witnessed paths under explicit byte/source budgets and an edges, paths,
or entrances objective. This is a deterministic reuse of accepted CLI
primitives, not a PyBot model, semantic similarity, dominators or theorem
proving. Unwitnessed candidates do not prove global absence.
Bounds: 1..32 distinct candidates (exact selection <=12), depth0..5,
edges1..500, source budget1..4000 estimated tokens, bytes1..262144.
The existing prepared graph, verified read-only source connection and
summary journal are reused. No new database or authorization is needed.

Local native-protocol witness on the accepted Nikolaou graph:
target lean:PD.Primes.Aux.missingPrime, candidate lean:PD.Primes.E',
depth2, max_edges100, source budget2000, byte budget32768, exact
selection objective edges. All three MCP calls FOUND. Rank distance1,
one ELABORATED_VALUE_DEPENDENCY edge; packet expansion exactly equals
the rank result; selected packet restores both rank and context exactly.
Canonical bytes 1166 / 2489 / 2768, elapsed 1.223 / 1.640 / 1.149s.
These are in-process MCP calls on real scoped workbench Turso and the
verified prepared DuckDB graph, not deployed ChatGPT acceptance or
controlled latency measurements. No collaboration correspondence used.


## Bounded FTS retry pilot (#162)

The hosted federation opts into a single retry of the Poincare lexical
FTS statement only. It does not repeat identity/provenance checks, binding,
other corpora, SQL errors, HTTP 429, authentication failures or graph
operations. The initial and repeat network timeouts remain five seconds
(socket timeouts, not strict wall-clock deadlines). The repeat is admitted
only if at least five seconds remain in a 20-second nominal lexical search
budget, measured from before fanout. This is an admission guard, not
cancellation of in-flight requests or a new end-to-end latency guarantee.
A timed-out provider statement may still consume resources.

On successful recovery, hits, ranking and coverage retain their original
meaning; `lexical_retry.outcome=RECOVERED` is a separate warning. On a
second typed failure the ordinary unavailable-corpus path remains intact,
with `lexical_retry.outcome=FAILED`. The receipt records the pilot source,
stage, first TIMEOUT, both elapsed times and the typed second failure (if
any). It is present only when a retry happened, independent of the verbose
observation window. The existing private request journal and review
include recovered cases; Tempo receives bounded outcome and both timings.
There is no raw error message, query text or credential in the receipt.
Normal reads do not add calls; the workbench per-database path stays
unchanged. A broader retry policy requires separate latency/quota evidence.

The prior optional heartbeat work remains inactive. No extra service,
schedule, permanent credentials or production route change is needed.

### Explicit reserve client candidate (#465)

Preview-only configuration `REPO_SEARCH_LEXICAL_BACKEND=postgres` and
`REPO_SEARCH_RESERVE_SOURCE=openai-euler`
selects the exact reserve Funnel host for source-scoped lexical evidence
searches with 1..5 hits, no grouping and local-rank. A dedicated client
token is supplied by the deployment secret store, never by a tool caller.
The route is disabled without the explicit selector and outside Preview.
The async HTTP exchange has a 20-second total deadline, disables redirects,
and validates catalog, source, artifact, query echo, candidate IDs, evidence
provenance and reported scoped search status (not extraction coverage). The operator pins the independently
accepted generation in REPO_SEARCH_RESERVE_GENERATION; the server reports the
actual successful read generation from the existing PostgreSQL observations.
This binds the response to the expected generation under the trusted server
model; it is not cryptographic attestation against a compromised server. Failure does not retry the primary source;
Eligible reserve queries exceeding the shared server bounds return
BLOCKED_QUERY_BOUNDS locally, without marking the corpus unavailable or
reading primary. Unrelated, broad and structural queries retain existing behavior.
The journal and trace retain only the enumerated `gce-reserve` route.
This is an opt-in candidate, not an automatic global failover or a change
to the accepted catalog. Live activation requires the separately qualified
reserve API and exact deployment identity.
### Reserve lexical HTTP candidate (#465)

`reserve_api.py` is a loopback-only candidate for the GCE reserve. It
reuses the existing PostgreSQL reader and agent search payload; one
accepted source (`openai-euler`), evidence mode, 1..5 hits, no SQL input,
graph, broad search, write, or administrative operation. The operator
supplies only a SHA-256 digest of a high-entropy service token; the
plaintext belongs to the authorized client, not source control. The
database connection is a local Unix socket with the dedicated reader
identity. The dedicated process refuses inherited PG-prefixed environment
variables, rather than accepting ambient libpq transport or session defaults. Authorization precedes body parsing and database access.
Requests have a closed JSON shape, 8 KiB body, 5-second body deadline,
512-character/16-word query bound, single active search, 256 KiB response
cap. Existing reader SQL budgets remain in force. No access logging or
raw exception details. The existing gateway lock supplies Starlette and
Uvicorn; the portable-journal lock supplies the PostgreSQL driver.
Test locally first; Funnel publication and Vercel integration require
separate exact review and runtime qualification. This interface is not
a global availability claim or a journal replacement.

### Shared reserve migration (#465)

Follow the [direct GCE delivery and import runbook](../../docs/postgres-operational-acceptance.md#operator-runbook-add-an-accepted-corpus-to-gce).
Prepare an exact accepted source offline using the main reserve-prepare
workflow, then deliver through the main IAP transfer workflow. On the existing
GCE host, the operator stages the verified archive
outside the database directory and executes `research/postgres-postings/reserve_materialize.py`
as the local PostgreSQL administrator with the work path, accepted source ID
and exact preparation revision. The loader validates the receipt, catalog,
split, layout, generation and scorer controls before import. It uses only
the local Unix socket, a global nonblocking load lock, the existing owner
role and transactional materializer. No Neon connection, new credential or
public write API. Explicit local ordered COPY readback compares every logical
field including SQL NULL and checks column identity/types and the same scorer
controls. Remote ordered SHA-256 remains the default; no automatic fallback. The original dedicated-shard capacity policy remains
unchanged; shared GCE applies a 16 GiB database ceiling and the existing
900 MiB Poincare qualification to that exact generation's relation footprint.
Preflight free disk must exceed 8 GiB plus four times verified CSV bytes;
this is a conservative estimate, not a guarantee of peak temporary/WAL usage.
Each success reports before/after bytes and remaining disk; independently
check the restricted reader and generation before removing the staging
archive. Stop on unknown postconditions or insufficient capacity. Retain
Neon generations during migration. Do not equate imported data with live
MCP/CLI coverage: each serving route must be separately qualified.

### Catalog-wide GCE HTTPS candidate (#465)

The existing authenticated reserve process can additionally serve
`POST /v2/search` when `REPO_SEARCH_GCE_CATALOG=1`. The v1 Euler pilot
is unchanged. V2 executes the existing generation-pinned lexical reader
and common federation/ranking on GCE; one request can cover the entire
accepted catalog, or one explicitly selected source. No SQL or caller
endpoint enters the request. Both routes share the same authentication,
request/response size limits and single in-flight HTTP gate.
V2 supports evidence/discovery, grouping and coverage ranking using the
existing engine. The small VM uses two concurrent database reads and
the existing 22-second request read budget; a deadline may produce
explicit partial coverage, never a false empty search. The HTTP client
has a 26-second total deadline. Limits remain 1..50 hits, 512 characters,
16 query words, 8 KiB request and 256 KiB response.

The operator-reviewed `gce_catalog_routes.json` binds each source to its
accepted artifact, split, committed generation and Git or archive
authority. Its current 56 pins were read independently from the verified
GCE receipt inventory. The client checks the request echo, exact catalog
and generation coverage, hit provenance and result shape. New accepted
corpus generations require an updated route document and coordinated
client/server catalog revision; changing IAM or importing old data is
not required.

### Opt-in native lexical reader (#465)

The local catalog-v2 server accepts the operator setting
`REPO_SEARCH_GCE_LEXICAL_ENGINE=postings|pg_fts`; omitted means `postings`.
The setting is not an HTTP/MCP argument. Exact declaration lookup, accepted
generation identity, source hydration/binding, graph context, coverage and
request deadlines remain shared. The native adapter requires pg_fts 1.18.5,
a valid positions-enabled index on the exact accepted generation and the
qualified split-dot-slash-v2 expression. Missing/incompatible indexes produce
an explicit integrity failure for lexical retrieval, not a miss or silent
fallback. Exact declaration lookup does not depend on that lexical index.

Before building indexes, the existing local database administrator uses the
versioned physical-index utility with `--prepare-native-extension`. This
creates pg_fts in the dedicated `rs_native_fts` schema, not public. The raw
index API is not granted to the reader; the schema and routine permissions
are checked. Only the existing non-login corpus owner can build indexes and
install the per-generation fixed search function. Its interface takes bounded
word queries and a result limit, never an arbitrary relation. It checks the
authenticated reader's existing source-table SELECT privilege, refuses
row-secured sources, and uses a fixed search path and fixed index. Hydration
remains in the ordinary reader's read-only snapshot. No new live role or
expanded reader table rights. A disposable fixture checks a real reader
login, ACL inventory and denial after removing its source-table read right.

After bootstrap qualification, use `--native-fts --source SOURCE` (then
`--all` after the pilot). The existing load lock, accepted generation
validation, bounded transaction and disk checks apply. Native builds have a
15-minute per-statement budget on the small VM; ordinary index builds retain
90 seconds, and query deadlines are unchanged. Existing postings
remain untouched. Rebuilding the same native index is idempotent; a
conflicting index is rejected, not dropped. Do not initialize the database
extension or activate this mode until the exact reviewed fixture passes.

Initially evidence means AND of word terms and discovery means OR, as before;
native BM25 ranking and tokenization are not exact SQLite score/rank parity.
Literal mathematical expressions and same-field phrase verification are
qualified research paths, not new public query modes in this change.
The reader rollback selector is `postings`, with the original indexes
retained. Do not select pg_fts on live GCE before exact package/version,
least-privilege, complete catalog coverage and end-to-end acceptance.
The old engine can still serve previous catalog snapshots if those
generations have no native index; do not activate pg_fts for a mixed fleet.

### Rollout without mixed catalog snapshots

The hosted GCE profile bundles the catalog from the exact source revision
used for the route document, rather than fetching mutable main on requests.
Search sends `X-Repo-Search-Catalog` with that catalog's SHA-256; lookup
already carries the digest and generation in its body. The server selects
only a known, operator-installed snapshot. Unknown or ambiguous digests
fail closed. The existing authorization, single shared request gate,
worker budget and read templates apply to both snapshots.

For a reviewed catalog selection, first deploy the pinned old client (before
changing main). Install the new versioned server release with the new
catalog/routes and set `REPO_SEARCH_GCE_PREVIOUS_SNAPSHOT` to the root-owned
previous release's code directory. This admits exactly current and previous
catalogs; headerless older search clients use the previous snapshot during
the transition. Qualify both digests, including old and new exact lookups,
then deploy the pinned new hosted client and update the CLI. Keep the
previous immutable generation and previous deployment until verification.
Remove the optional previous snapshot setting only after old clients have
retired; missing headers then select current. This is a bounded compatibility
window, not an arbitrary historical catalog API. Roll back client aliases
to the pinned old deployment while the previous snapshot is retained.


Regenerate the document when the accepted catalog changes. On GCE, under the
existing read-only OS identity and versioned runtime, obtain the generation
map with `discover_generation_pins(catalog, conn)` from `runtime_postgres`;
require no ambiguous entries and exact roster equality. Pass the JSON map
(no credentials) to the reviewed checkout:

    PYTHONPATH=src python3 scripts/build_gce_catalog_routes.py < verified-pins.json > /tmp/gce_catalog_routes.json

Compare the generated document against the existing one, commit the reviewed
replacement under `research/stateless-serving/gce_catalog_routes.json`, and
qualify the synchronized server and client revisions. No manual per-source
IAM rule is required.

The shared candidate client is selected by
`REPO_SEARCH_LEXICAL_BACKEND=postgres`,
`REPO_SEARCH_POSTGRES_PROFILE=gce-https` and the existing
`REPO_SEARCH_RESERVE_TOKEN` from the authorized client secret store.
Hosted activation remains Preview-only. Both the CLI and hosted MCP use
the same CatalogReader and the existing locked HTTPS transport
(`httpx2` from the gateway lock). The accompanying
`POST /v2/lookup` adapter uses only the existing fixed PostgreSQL read
templates, selected by operation identity rather than supplied SQL.
Each lookup checks the catalog and exact immutable generation and binds
the parameters. Context and overlap continue to use the same local
DuckDB or hosted Layerbase graph algorithms, with a 22-second budget per
remote context view. No new graph credential is needed.
The candidate must not replace the live full workbench/MCP profile until
context, broad coverage, installed client runtime and actual protected
transport are qualified. There is no silent fallback to Neon.

### Hosted invocation deadline (#465)

The staged Vercel function has a 60-second outer execution limit. This
does not extend the GCE lexical read budget (22 seconds). The previous
30-second limit killed composed discovery calls with HTTP 504 even when
all 56 lexical corpora responded. Native invocation records on
2026-12-12 confirmed three timeouts at approximately 30 seconds; exact
discovery replay returned a degraded result in 28.283 seconds.
This is outer-envelope mitigation, not a universal discovery latency
bound or a relevance repair. Provider timeouts and explicit incomplete
context/graph results remain meaningful; the composed operation still
needs an end-to-end budget if measured calls exceed the envelope.
