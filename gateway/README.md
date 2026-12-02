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
checkout revision at startup. The fixed owner-only state directory is
~/.local/state/theseus-repo-search-mcp (events.sqlite, spans.jsonl).
The trusted Python test entry point uses isolated disposable directories;
it is not exposed as an MCP operation. No server is installed or running
persistently by this change.

## Next acceptance boundary

Before a remote App: select a supported private authenticated transport and
verify the existing governed credential boundary; evaluate OTLP export to the existing Grafana/Tempo with sanitized attributes,
delivery/failure checks and bounded retention; verify actual private
ChatGPT tool discovery/call and feedback/readback. Keep the existing CLI
operational and avoid new infrastructure unless evidenced necessary.
