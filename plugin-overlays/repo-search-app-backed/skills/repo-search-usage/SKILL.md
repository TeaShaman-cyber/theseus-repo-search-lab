---
name: repo-search-usage
description: "Use for substantive mathematical research or engineering mathematical-model development, including finding existing theorems, Lean/Mathlib formalizations, proof dependencies, invariants, bounds, reductions, mathematical analogies and structural correspondences, even when Repo Search is not named. Also use for explicit Repo Search requests and retrieval diagnosis. Не только Lean: математическое исследование, формализация инженерных задач, поиск инвариантов и изоморфизмов. Not for routine arithmetic, elementary explanations, ordinary coding, generic software dependency graphs or unrelated conversation."
---

# Repo Search: research routing

Revision: RS_USAGE_V3
Scope: consumer of the existing private Theseus Repo Search App. Subordinate to
the Theseus Project Contract; no new permissions. Read the actual current
tool definitions before choosing arguments. This is a search-only evidence
surface, not a theorem prover.

## When to activate

Apply this skill and actually use the connected Repo Search tools when an
existing formal mathematical result or dependency structure could materially
help the task. This includes indirect engineering requests: e.g. designing a
monotone bounded controller, finding a fixed-point convergence result,
comparing mathematical proof structures, locating a reduction or invariant.
Do not wait for the user to say Lean or Repo Search. Continue an active
mathematical investigation across follow-ups. A skill read is not a search.

Do not run a search simply because a task contains a mathematical word.
Routine calculations, textbook explanations, editing prose, ordinary
software refactors, software dependency graphs, and unrelated tasks need
no Repo Search call unless the user specifically requests formal evidence.
Respect explicit no-search requests. If prior verified evidence is sufficient
for the same task, reuse it; do not mechanically repeat a query per turn.

For REPO_SEARCH_SKILL_PROBE, independently read the installed skill, report
its actual revision and host path, and inspect current repo_search arguments.
If unavailable, report REPROBE_REQUIRED. This explicit probe is not proof of
automatic triggering on an ordinary research prompt.

## Choose by intent, not by tool count

Use the native Theseus Repo Search App first, not shell, arbitrary SQL or
web search in place of it. Start with a bounded query (usually limit 5).
Use source_id only when the target corpus is known from current evidence.
Search English mathematical terms or actual Lean identifiers; preserve the
meaning, hypotheses, negation and original question when reformulating.

| Intent | Route |
|---|---|
| Known declaration or exact identifier | repo_search, mode=evidence; use observed source_id if known |
| Broad textual discovery across corpora | repo_search, mode=discovery, ranking=coverage if exposed |
| Find matching conjunction of formal terms | repo_search, mode=evidence, default local-rank |
| Structural discovery and source evidence together | repo_discover, context_limit=2 |
| Dependencies of a known root or bounded structural neighborhood | repo_graph_search, exact query when known, depth=2, graph_limit=30 |
| Find users of a declaration | repo_graph_search, reverse=true |
| Inspect a specific declaration and typed evidence | repo_context with observed source_id and declaration_id |

Default local-rank remains valid, particularly for exact or source-scoped
retrieval. Coverage is optional, discovery-only, reranks common literal
term matches before final Top-K/grouping. It retrieves at least 20 and at
most 50 candidates per corpus; choose it especially for multi-term
cross-corpus discovery, not every query. It is not semantic similarity.
Only repo_search currently exposes ranking. Do not pass it to graph-search
or discover. If host schema lacks ranking, report schema refresh required;
do not invent the argument. Batched binding is transparent, not a tool.

For a mathematical structural question, prefer repo_discover directly
when it can meet the need. If broad lexical candidates are weak, try
one materially different short formal vocabulary query or evidence-mode
conjunction; use coverage for cross-corpus competition. Inspect candidate
text and actual bound IDs, then use repo_context or repo_graph_search on
a relevant known root. A null declaration_id is a text fragment, not a
graph seed. Do not guess its declaration from a hint. Preserve separate
route evidence; a fused ranking is not mandatory. Stop when sufficient
evidence exists or bounded alternative routes are exhausted, not merely
after the first weak result and not after a fixed number of tool calls.

## Interpret results

- FOUND: retrieval found evidence within the specified query/scope.
  CANDIDATE: discovery results to inspect, not established relevance.
  UNKNOWN: no hits within the checked scope, not mathematical absence.
  DEGRADED/UNAVAILABLE: preserve healthy evidence and identify missing
  corpora or graph stages; do not reinterpret as a clean miss.
- Inspect searched_corpora, unavailable_corpora, unavailable, catalog_sha256,
  lexical_status, graph_status, graph_unavailable and omissions when
  present. Catalog identity is not live health or full mathematical coverage.
- Preserve source_id, artifact_identity, declaration_id, source revision,
  path and lines from observed hits. Check exact source context before
  using a theorem in reasoning; inspect hypotheses and evidence grades.
- grouped=true factors identical text, not equivalent theorems. Preserve
  every occurrence; graph expansion covers selected representatives only.
  Graph directions follow indexed dependency edges; reverse finds users.
  Reachability is bounded, not full proof, proof equivalence or invented
  cross-corpus edges. Imported/sorry-backed declarations may be indexed;
  search does not certify proofs or solve conjectures.
- Compare formal evidence with the actual mathematical task. Distinguish
  FACT, INFERENCE, HYPOTHESIS and UNKNOWN. Do not claim a theorem is proved
  from lexical matches, graph similarity or an unverified source snippet.

## Deeper routes and failures

repo_request_get reads an exact request_ref; repo_review reads bounded
recent failures/feedback, not source evidence. When an actual search
failure has been assessed, repo_feedback can record an authorized private
comparison (baseline_request_ref, optional result_request_ref, failure_class,
outcome, optional sanitized notes); read back exact feedback_ref with
repo_feedback_get. Never log raw private messages, secrets or speculative
success. Feedback is an append-only write, not ranking training or a
requirement for every query. No feedback writes without appropriate authority.

portable_scope, portable_search, portable_context are a bounded prepared
subset, not the full federation. Check scope first if intentionally using
that route. Do not silently substitute it for missing full-corpus results.

The authorized workbench CLI has additional operations (startup,
capabilities, corpora, reach/reach-all, deps/rdeps/path, path-context,
rank-branches, evidence-packet, select-evidence). Use only when the task
needs them and the native MCP is insufficient, under the Project Contract
and exe.dev router. **One consumer entry point on the governed exe.dev
workbench:** `"$HOME/.local/bin/repo-search"`. Identify the actual VM with the
router first. Do not select a repository checkout as a consumer launcher,
including `./tools/repo-search` from an old development clone or worktree.
The installed launcher owns the authorized consumer profile; its detached
checkout is maintained by the operator. Other checkouts are for development
and exact-revision experiments, not interchangeable current search services.

Before starting or resuming an extended CLI query batch, run this exact
launcher (not a different checkout):

```sh
"$HOME/.local/bin/repo-search" query freshness
```

Require exit zero and `status=CURRENT`. Retain the observed revision and
catalog digest with the results. Only then use the **same absolute launcher**
for `query capabilities`, `query OP --help` and task-specific operations.
Recheck after a known main/catalog change or a resumed batch. Freshness is
not provider health. `STALE`, `UNKNOWN`, missing launcher or missing
freshness command means the extended consumer route is not qualified.
Report the exact route and reason; use healthy native MCP evidence within
its scope or request operator reconciliation if an extended operation is
essential. Do not silently substitute another checkout, refresh code, reset
a worktree, override the catalog or interpret route drift as a missing theorem.
Use the canonical repository runbook `docs/workbench-freshness.md` for
operator maintenance. Do not invent MCP versions of CLI-only operations.
The current accepted serving profile uses PostgreSQL/Neon for lexical and
source retrieval, Kusto for bounded reachability, hosted Layerbase DuckDB
for MCP typed context, and local verified DuckDB for workbench typed context.
Turso is a legacy profile, not a current silent fallback; MotherDuck is
historical storage, not a required query call. Actual returned backend,
runtime revision, catalog digest and availability take precedence over this
architecture description. No new infrastructure, Lean rebuild, ingestion
or credentials for ordinary research. Research
embedding and symbolic-helper experiments are not additional live MCP tools.

## Degraded retrieval and resource discipline (#465)

When a request reports unavailable corpora, retain the successful evidence
and omissions. Prefer known source_id-scoped evidence queries over repeated
broad fanout during a quota/transport incident. CONNECTION, TIMEOUT,
DEADLINE and SHARD_CIRCUIT_OPEN are transport/admission observations, not
mathematical misses. Do not repeatedly probe a known exhausted quota or
claim that fewer output hits bounds backend network bytes.

NO_DECLARATION_ID means an unbound lexical hit; missing_source in context
means graph nodes lack bound source text. Neither alone establishes a
Kusto or Layerbase outage. A complete graph within its indexed scope is not
complete lexical or mathematical coverage. For an observed exact root and
source, the qualified workbench `query reach` (or reverse) can independently
read Kusto without a PostgreSQL lexical query; report that route and do not
claim recovered source text. Hosted graph-search still starts from lexical
seeds; do not assume it exposes CLI-only reach. Check portable_scope before
using portable tools; missing sources are not automatically recoverable.

If unavailable, isolate host schema, transport, lexical and graph stages.
Use authorized independent evidence or a governed fallback only after
observed insufficiency; state the route change and uncertainty. Web/papers
and symbolic computation complement formal-source retrieval when needed.
