# Local MCP / observability pilot (#123, #162)

This is a private **local stdio** pilot, not a deployed ChatGPT App or remote
HTTP gateway. It uses the official MCP Python SDK 2.3.0 and OpenTelemetry SDK
1.45.3 in an isolated locked environment. The existing installed read-only
Repo Search CLI executes all retrieval. There is no new query engine, corpus
schema, cloud database, or automatic relevance adaptation.

## Contract

- Nine tools: repo_startup, repo_corpora, repo_search, repo_discover,
  repo_context, repo_request_get, repo_feedback, repo_feedback_get, repo_review.
  Prefer discover for structure, context for exact evidence; the pilot does not
  yet expose every CLI operation.
- Fixed allowlist and bounded query arguments; no arbitrary command, shell,
  SQL, catalog path, credentials or provider settings from the MCP caller.
  Search payloads are preserved under result, except sanitized CLI failures.
  A nonzero process failure or malformed response is not a zero-hit result.
- Each valid retrieval invocation generates an independent random request_ref.
  A private SQLite summary stores actual elapsed time, configured CLI revision,
  catalog, coverage counts, stage statuses, graph failure codes, omissions and
  trace_id. This is separate from corpus authority. The configured revision is
  trusted local launch metadata, not an attestation of a mutable launcher.
- OpenTelemetry records request/CLI parent-child spans, explicit feedback
  spans and actual client-side backend timings from the opt-in bounded
  [stage protocol](../docs/query-stage-telemetry.md). The gateway validates
  stage names, schema and measured time window before emitting child spans
  under the same CLI span. Request summaries retain stage_status and per-stage
  call/error counts and measured duration sums. OBSERVED means valid
  observations without detected truncation, not exhaustive coverage;
  PARTIAL covers rejected/truncated/interrupted events. NOT_REQUESTED and
  NOT_OBSERVED remain distinct. Nested/concurrent durations overlap.
  trace_status is the SQLite journal write/readback status, not exporter
  delivery. Export is private local JSONL only; no OTLP network exporter
  or Grafana dashboard is enabled.
- Explicit feedback links a real baseline and optional follow-up request,
  failure class, outcome and bounded optional notes; exact replay is idempotent.
  A FOUND result can be OFF_TARGET. Review returns bounded recent problematic
  requests and feedback summaries; notes are only available by explicit
  feedback-ref lookup. No automatic policy mutation.
- No raw query/source text, raw stderr, credentials or notes in request
  summaries/spans. Explicit notes are private SQLite content. This local
  single-user prototype relies on the OS principal and owner-only directory,
  not remote authentication or tenant isolation. Do not expose it directly on
  a network, do not send its journal to public Git, and do not treat it as a
  credential-isolated production service. Long-term retention/rotation,
  remote auth and restricted data-plane credentials remain deployment gates.

## Run

From the repository root on the authorized workbench, with the existing CLI
profile (do not copy credentials into config):

```sh
cd gateway
uv sync --locked --no-build --python 3.12
.venv/bin/python -B -m unittest discover -s . -p 'test_*.py'
.venv/bin/python -B live_smoke.py --cli "$HOME/.local/bin/repo-search" --revision "$(git -C "$HOME/work/repo-search-cli" rev-parse HEAD)"
```

The smoke uses a disposable private journal and real stdio client, compares
seven direct result payloads, and verifies persisted request/feedback/span
correlation including all six measured stage types before deleting its temporary directory. The checked-in receipt
is a sanitized canary summary, not a live journal or reusable request ref.
The deterministic transport test also covers legacy/auto negotiation, restart,
invalid input, feedback replay, and local span correlation.

For a **local** client the governed workbench launch is
`gateway/.venv/bin/python gateway/server.py` with no path or command
arguments. It uses the installed CLI and observes the current installed
checkout revision at startup. The installed launcher must first pass the operator's explicit freshness
check in [the workbench runbook](../docs/workbench-freshness.md). The normal
`server.py` entrypoint observes a clean checkout revision through the actual
launcher startup receipt, then checks the same revision before and after each
query. A mismatch or unavailable observation rejects the result with
`CLI_REVISION_UNVERIFIED`; no backend stage events from an unverified result
are credited to the pinned revision. These checks do not contact GitHub
during queries and do not guarantee exclusion of concurrent changes; update
only an idle workbench and restart a local gateway after a promotion.
The fixed owner-only state directory is
~/.local/state/theseus-repo-search-mcp (events.sqlite, spans.jsonl).
The trusted Python test entry point uses isolated disposable directories and
can explicitly supply a revision probe or a synthetic test identity;
it is not exposed as an MCP operation. No server is installed or running
persistently by this change.

## Next acceptance boundary

Before a remote App: select a supported private authenticated transport and
verify the existing governed credential boundary; evaluate OTLP export to the existing Grafana/Tempo with sanitized attributes,
delivery/failure checks and bounded retention; verify actual private
ChatGPT tool discovery/call and feedback/readback. Keep the existing CLI
operational and avoid new infrastructure unless evidenced necessary.

## Compact OTLP export (operator-only, #162)

The local detailed trace remains the source of operational evidence. The
optional export utility selects one completed request by exact request_ref
from the fixed private journal. It validates the SQLite record and original
trace identity, keeps the request/CLI spans and up to eight actual failed
backend spans, preserves original timestamps and parent identities, and
adds bounded per-stage counts, error counts and measured duration sums.
Successful backend spans remain local. Durations overlap; the sums are not
wall-clock totals. It never includes raw queries, SQL/KQL, source text,
feedback notes, arbitrary span events or raw error messages.

Prepare only (no network, no credentials required):

```sh
cd gateway
.venv/bin/python -B otlp_export.py REQUEST_REF
```

This reports the exact compact protobuf digest, byte count, original trace ID,
and observed/exported/omitted span counts. The journal is not rotated or
truncated by this command. Files beyond the 64 MiB snapshot bound require
operator-managed retention; the utility fails closed. Maximum export:
10 spans and 32 KiB per invocation.

The explicitly selected `--send` mode is an operator-only one-shot upload
to the existing Grafana Cloud HTTPS OTLP trace endpoint. It requires separately
configured REPO_SEARCH_OTLP_ENDPOINT (full /otlp/v1/traces URL),
REPO_SEARCH_OTLP_INSTANCE_ID and REPO_SEARCH_OTLP_TOKEN with traces:write
scope. Never paste tokens into chat, Git, shell arguments or logs. Do not duplicate
Session Search's credential into files or another secret store. Provisioning and runtime injection are separate
operational acceptance steps. No automatic remote exporter is enabled.

### Existing governed exe.dev keyring route

On the authorized Theseus workbench, the existing shared Grafana Cloud
stack `tealaphid71` is already configured. Read the
[cloud-shell provider documentation](https://github.com/TeaShaman-cyber/theseus-cloud-shell/blob/main/providers/exe-dev/README.md)
and [Session Search #109](https://github.com/TeaShaman-cyber/theseus-session-search-lab/issues/109)
before diagnosing authentication. The gcx stack OAuth and OTLP ingest
credential are distinct; absent environment variables or failed Cloud
platform API authentication do not prove an ingest key is missing.

Verified 2026-12-02 after owner instruction to reuse the existing keyring:
GNOME Secret Service entry label `Theseus-Session-Search-Grafana-OTLP`,
selector `app=theseus, credential=session-search-grafana-otlp`. It stores
the percent-encoded Authorization Basic header assignment, not a raw token.
The explicit `--send --keyring` route reads that existing entry privately,
validates unified OTLP instance 1891821, and sends only to the exact documented
Grafana host `otlp-gateway-prod-eu-west-2.grafana.net`. It creates no key,
does not alter the existing policy, and does not expose the secret to the
MCP caller, command arguments, output, or files. The existing policy also
has metrics:write; this utility uses only the trace endpoint.

```sh
.venv/bin/python -B otlp_export.py REQUEST_REF --send --keyring
```

The [live canary receipt #162](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/162#issuecomment-7343828430)
records a real HTTP 200 and independent gcx exact-trace readback using this
credential and format. The operator-only route is not an MCP tool.
Do not reset gcx OAuth, create duplicate credentials or request broad Cloud
permissions merely because the environment credential route is unconfigured.

One HTTP POST, no redirect, no automatic retry. An OTLP 200 acknowledgement
is ACCEPTED_NOT_VERIFIED, not proof of Tempo visibility; partial acceptance
and ambiguous transport failures are distinct. Read back the exact original
trace ID with the existing governed Grafana CLI (gcx traces get), verify
identity and retained span inventory before claiming remote acceptance.
Do not blindly resend an ambiguous attempt. Local state is unchanged.
The offline tests use an isolated loopback receiver and synthetic credentials;
they do not prove cloud ingest permissions.


### Transport observations (#162)

Failed lexical corpus rows may include a finite transport class, HTTP status
when observed, and monotonic elapsed milliseconds for the failed worker.
The request summary retains only validated fields, correlated by request
and trace reference. Existing records remain readable. See
[transport diagnostics](../docs/transport-diagnostics.md). The outer
`failure_layer` describes the wrapper execution, not a claim that all
corpora succeeded. A completed DEGRADED response can have failure_layer
none. No raw HTTP body, URL, credential, query or source is copied into
the diagnostic fields. Compact OTLP export remains unchanged.
