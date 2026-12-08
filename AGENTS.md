# Repository Search agent contract

Read `README.md` -> **Purpose and scope (SEARCH-ONLY)** and the
[Repository Lens design](docs/superpowers/specs/2026-09-16-repository-lens-design.md)
before proposing or implementing a change. These version-controlled documents
define the enduring product scope. Issues and PRs are coordination/evidence,
not a replacement for that scope.

- **Do:** index accepted formal-mathematics sources; retrieve existing Lean
  declarations and statements (including admitted statements); search lexical
  text and bounded dependency graphs; return provenance and honest evidence
  boundaries. Optimize actual search usefulness, latency, multi-corpus access,
  and disposable-index recovery.
- **Research purpose:** expose formal mathematical structure for downstream
  research: decompositions, dependency cones, invariants, reductions, bridge
  theorems, and justified structural correspondences/isomorphisms. Landmark solved
  formalizations (for example FLT and Poincare) are control/reference corpora for
  testing those methods. Human discovery history is not required input and must
  not be substituted for formal source structure.
- **Do not:** attempt to prove theorems, introduce proof certification, or
  require theorem-level axiom audits as a condition for indexing, searching,
  onboarding, or accepting a search-runtime improvement. Historical audit
  artifacts may remain as provenance and should not be erased.
- **Preserve the runtime boundary:** Lean may run in producer acceptance to
  extract indexed evidence. An accepted-artifact consumer/query must not
  rebuild Lean sources or require a proof audit. Searches over `sorry`-backed
  declarations remain valid retrieval, never proof claims.
- **Before expanding scope:** ask whether the work improves locating or
  contextualizing existing formalized mathematics. If not, leave it out of
  Repository Search absent explicit, separately scoped authorization. Do not
  interpret old proof-audit issues or QA fixtures as a product roadmap.
- **Cloud resources:** before creating Turso or MotherDuck resources, record the
  exact intended target, owner Issue, purpose, source identity and retirement
  condition; reconcile actual resources at completion or record pending cleanup.
  Follow [cloud resource housekeeping](docs/cloud-resource-housekeeping.md).
- **Future corpus intake:** follow the [producer efficiency runbook](docs/producer-efficiency.md).
  Use Codespaces for interactive heavy diagnosis and hosted CI for reproducible
  acceptance; keep exe.dev/MarcoPolo orchestration bounded. Preserve exact
  source, extraction scope, and producer identity. Enable candidate
  optimizations only after the applicable parity and recovery checks.
  For native-path graph shard intake, use the versioned plan and reusable
  producer workflow described in the runbook; do not hand-copy a monolithic
  producer for a known expensive multi-root corpus.
- **Durable corpus artifact storage (standing owner authorization):** GitHub
  Immutable Releases under `accepted-artifact/<source-id>/<identity-prefix>`
  are our research-data persistence mechanism, not product releases.
  Once an in-scope corpus package passes the existing source/license,
  producer, independent consumer and package verification gates, publish
  it and verify the immutable tag and exact assets without asking the owner
  again. This applies to every current and future corpus intake in this
  repository, not just one queue or batch. See [the standing authorization](README.md#durable-artifact-storage).
  Catalog selection and live projection checks remain separate.
- **Corpus selection:** follow [coverage acceptance](docs/corpus-coverage.md).
  Record intended graph scope, explicit exclusions, and meaningful live
  Turso+Kusto witnesses before changing the accepted catalog. Do not equate
  graph availability or count parity with mathematical coverage.
- **Startup and whole-system reports:** run `./tools/repo-search query startup`
  at task start/resume and before whole-system reports. It lists all components,
  current local catalog counts, routes and checks without network access. Cover
  every listed component in system reports, marking unverified health explicitly.
  Run only task-relevant live checks; startup is not a health probe.
- **Research query discovery:** follow the [README command guide](README.md#unified-agent-query-cli-read-only)
  and inspect capabilities or operation help. For research consumers on the
  governed exe.dev workbench, use only `"$HOME/.local/bin/repo-search"`.
  Before starting or resuming an extended query batch, run
  `"$HOME/.local/bin/repo-search" query freshness`; require exit zero and
  CURRENT, then use that same launcher. Relative `./tools/repo-search` is
  for deliberate development/QA or exact-revision replay only. The startup
  instruction above concerns the development checkout, not consumer routing.
  STALE/UNKNOWN (or an old launcher without this operation) requires explicit
  revision/catalog reconciliation, not a silent switch or automatic update.
  Follow [workbench freshness](docs/workbench-freshness.md). Select by intent: `discover` for structural discovery and
  bounded source context, `graph-search` for graph discovery alone,
  `reach/reach-all` for known roots, `context` for source evidence, `search`
  for text only. Exact-target helpers (`path-context`, `rank-branches`,
  `evidence-packet`, `select-evidence`) require known identities. Inspect
  statuses and omissions, not just process exit. Do not rebuild Lean or
  provision new backends for queries.
- **Readable control flow:** prefer a linear flow, early returns and guard
  clauses when they reduce nesting and cognitive load. Use `else` when it
  expresses mutually exclusive alternatives more clearly. Preserve behavior;
  do not remove syntax or split functions merely to improve CRAP or complexity
  scores. Treat metrics as diagnostic evidence, not design targets.
- **Verify:** use the repository's `./tools/dev/check` first. For search-runtime
  changes, also exercise real cold/warm corpus queries and report absent or
  unavailable corpora explicitly; green unit tests alone do not prove usability.

Prefer existing narrow Issues for coordination, small reversible changes, and
exact-head readback. These instructions supplement rather than replace the
project contract and the selected governed runtime rules.

## Helper SpecD workflow (#265)

Only the new symbolic helper is covered initially. For changes to
`src/theseus_repo_search/helper_*.py`, use the pinned native SpecD CLI
(`./tools/specd/install`, Node 22), compile the applicable spec context,
create a native change, validate proposal/spec/verify/design/tasks before
implementation, and archive after verification. List exact affected paths
in the design's Affected areas section. Run
`SPECD_DIFF_BASE=$(git merge-base HEAD origin/main) ./tools/dev/specd-check`
on the committed candidate. The hosted workflow checks the exact PR head
against the event base. Structural coverage does not prove semantics;
require requirement-linked tests and independent review. Existing search
operations and catalog acceptance are unchanged. SpecD is development-only.
