# theseus-repo-search-lab

## License

The original software and documentation of Theseus Repository Search are
available under the [Apache License 2.0](LICENSE). Third-party source code,
fixtures, formal mathematics corpora, source excerpts and corpus-derived
artifacts retain their applicable upstream licenses and notices; they are not
relicensed by this repository's license. See [Third-party material and corpus
licensing](THIRD_PARTY.md) for scope, attribution and exact-source pointers.

## Purpose and scope (SEARCH-ONLY)

Theseus Repository Search is a fast, dependable retrieval tool for formalized
mathematical corpora, initially Lean. Given a question or declaration, it locates
existing theorem statements, declarations, dependency neighborhoods, and bounded
source context across accepted corpora, with exact provenance and evidence grades.
Statements with `sorry` are searchable. **The tool does not prove theorems,
certify proofs, or determine mathematical truth.**

### Mathematical research purpose

Repository Search exists to make the **formal structure of existing mathematics**
queryable for research. The useful object is the machine-readable mathematical
structure itself: theorem/declaration interfaces, proof dependencies, bounded
dependency cones, decompositions into subproblems, explicit reductions, preserved
invariants, bridge theorems, and mathematically justified structural
correspondences or isomorphisms. These structures can be compared across corpora
to generate and falsify candidate transfers to other mathematical problems. A
structural analogy is not a bridge unless its assumptions and evidence survive
that comparison.

Formalizations of difficult solved problems are therefore valuable **control and
reference corpora**. In particular, complete or substantial formalizations around
landmark results such as Fermat's Last Theorem and the Poincare theorem, plus
formalized Millennium Prize problem work where available, let the research layer
test whether decomposition, invariant, reduction, and bridge-retrieval methods
recover useful formal structure. Unsolved-problem corpora provide a separate test:
can the same lens expose bounded missing seams or candidate correspondences without
claiming a proof.

The historical human path by which a theorem was discovered is **not required**
for this research objective and is not a Repository Search acceptance input. It
may be retained as external historical context, but it must not replace or distort
the formal dependency/reduction structure extracted from the mathematical source.

Accepted source revisions and immutable release artifacts are authoritative inputs.
SQLite/FTS indexes are disposable, reproducible search projections. A lexical
match or dependency path is retrieval evidence, not a proof verdict. Corpus-class
and historical axiom evidence may prevent false proof claims, but additional
`#print axioms` audits and proof-eligibility upgrades are **not prerequisites**
for indexing, onboarding, or querying a corpus.

The normal engineering objective is useful, fast, reliable search: one query
across accepted corpora, exact result provenance, honest missing/partial signals,
and automatic recovery of disposable indexes when runtimes change. Producer-side
Lean builds may be needed to **extract** an accepted corpus; query-time consumers
must not require Lean or fresh proof audits. Independent proof research or proof
certification belongs to an explicitly separate task and authority domain,
never an implicit Repository Search acceptance gate.

The [Repository Lens design](docs/superpowers/specs/2026-09-16-repository-lens-design.md)
defines the underlying retrieval architecture. The root [AGENTS.md](AGENTS.md)
carries this permanent scope into agent work; Issues and PRs document delivery
and historical decisions, not the enduring product definition.

## Current project status (2026-12-11)

The canonical [accepted catalog](producer/accepted-corpora.json) selects 56
corpora/slices. The active private MCP uses PostgreSQL/Neon across ten
physical shards for lexical/source retrieval, Layerbase for hosted typed
graph context, Kusto for analytical reachability and Layerbase or local DuckDB for CLI
split context. The same catalog binds all three live data projections.
Immutable GitHub releases remain recovery authority. The Dec 11 operational
snapshot (#465) is DEGRADED: network-quota exhaustion on shards 05/10
leaves three lexical corpora unavailable, while all 56 graph metadata
identities match the catalog. Treat that as a dated observation, not a
permanent shard roster or an availability guarantee. Check current receipts.

Data-only updates of the three corpora restored 1,156 source bindings while
preserving 446,830 typed edges. Native MCP verified both catalog transitions
without a server redeployment. See [data-generation runbook](research/stateless-serving/data-generations.md)
and [#349](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/349).
Provider-enforced reader credentials and a bounded catalog freshness guarantee
remain open; the observed CDN delays are not a service-level guarantee.

[Current roadmap #37](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/37)
and [Project #5](https://github.com/users/TeaShaman-cyber/projects/5) distinguish
selected corpora, new source candidates, retrieval improvements, and operational
debt. Next corpus candidates: bounded statistical formalizations (#362), timed
and hybrid system scope (#363). These are not accepted until independent
qualification and catalog selection. Generated declaration source links (#364)
are separate from the completed same-line attribute repair.

## Start a mathematical search

On the governed exe.dev workbench, use the installed consumer launcher.
Proceed with the research query only after freshness returns CURRENT:

```sh
"$HOME/.local/bin/repo-search" query freshness &&
  "$HOME/.local/bin/repo-search" query startup &&
  "$HOME/.local/bin/repo-search" query discover 'permutation' --source clrs-lean
```

Do not substitute a checkout-local launcher for consumer queries. Development
and pinned replay are separate routes; see [the complete command guide](#unified-agent-query-cli-read-only).
Startup is offline orientation, not a live health check. Discovery combines
lexical search, bounded graph expansion and up to two exact source contexts.
Inspect the returned statuses and omissions before drawing conclusions. For
other tasks, use `query capabilities` and `query --help` rather than memorizing
backend names. No Lean installation is needed for queries.

## QA cadence

The canonical local gate is `./tools/dev/check`; run it for every implementation commit.
For the helper SpecD QA, first use Node 22 and `./tools/specd/install`
(the locked development toolchain; not required for queries). See [AGENTS.md](AGENTS.md)
for the scoped native change lifecycle.

On local Linux, fresh worktrees share the locked SpecD installation under
`~/.cache/theseus-specd` (override with `SPECD_CACHE_ROOT`). Cache identity includes
package and lockfile, installation recipe, Node version/ABI, platform, glibc and
npm version. The installer serializes cold setup and validates the CLI and
native SQLite binding before reuse; hosted CI stays isolated. An existing
physical installation is not migrated automatically. Remove only a verified
worktree's symlink when retiring it, never the shared cache while referenced.

The [advisory CRAP report](qa/crap/README.md) measures per-function change risk
from native tests on PRs. Use it with mutation and integration evidence to
prioritize debt; scores do not gate acceptance.

Hosted acceptance is phase-specific rather than one mandatory producer+consumer run for every change.

- **Producer-affecting changes** — source revision/descriptor, extractor/toolchain pins, normalization contract, or another producer-fingerprint input require the applicable hosted producer path (generic smoke or qualified bounded producer; see the runbook). The exact producer artifact is accepted on a hosted runner and may then be promoted to an immutable accepted-artifact release.
- **Consumer-only changes** — retrieval, projection, replay, context, receipt, or research-smoke changes may reuse an unchanged accepted producer artifact from an immutable release. The exact current consumer head must still verify the release/tag/assets and producer fingerprint, build a fresh disposable projection, and rerun the relevant consumer checks.

Any later head change invalidates a hosted claim about that head. Ordinary producer reuse is allowed only while the complete producer fingerprint still matches; drift returns `REBUILD_REQUIRED`. The separately reviewed [lexical-only refresh route](docs/producer-efficiency.md#lentil-lexical-refresh-packaging-pilot-349) can produce a new artifact from the verified immutable baseline graph and exact pinned source without another native Lean build, provided independent hosted parity and source-free replay establish unchanged graph/authority and no lost source bindings. Packaging currently admits only the three exact reviewed generations, not arbitrary normalization changes. Missing, corrupt, or unverifiable release evidence fails closed.

## Hosted acceptance runtime routing

The heavy producer workflow remains the acceptance surface when source-owned computation is causally relevant. Its `consume-artifact` job runs on a fresh hosted runner and consumes the normalized Actions artifact without source checkout or Lean rebuild.

Accepted producer artifacts can additionally be packaged deterministically and promoted to **GitHub Immutable Releases**. Release assets are durable accepted inputs; GitHub Actions artifacts remain transient transport inside producer/acceptance runs. A release-backed consumer verifies the immutable release and exact assets, binds the tag to the accepted repository head, verifies the package and current producer fingerprint, then rebuilds fresh consumer state.

Runtime roles are explicit:

- **GitHub Actions** — default reproducible hosted acceptance surface, using either the heavy producer path or the release-backed consumer-only path according to the changed phase.
- **GitHub Immutable Releases** — durable store for already accepted producer artifacts and their canonical acceptance metadata; never a substitute for fresh consumer verification.
- **Codespaces** — on-demand interactive/differential debugging when an independent runtime comparison is useful.
- **exe.dev / MarcoPolo** — governed orchestration and bounded checks, subject to the project runtime rules. Heavy producer builds belong on hosted runners, not these workbenches.

Ordinary self-contained release consumption needs no upstream checkout, Elan/Lake setup, Lean build, or caller-supplied `--source-root`. A [source-referenced release](docs/producer-efficiency.md#source-referenced-git-release-packages) may recover the exact pinned Git source to reconstruct its omitted member, with hash verification, but never builds Lean. A need for source-owned computation belongs in producer acceptance or forces `REBUILD_REQUIRED`.

### Durable artifact storage

The owner explicitly grants standing authorization (reaffirmed 2026-12-01,
[#37](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/37#issuecomment-7326640251))
to persist verified, in-scope corpus artifacts in this project's GitHub
Immutable Releases. This is a storage and recovery mechanism, not a product
release, and is part of ordinary corpus intake. It covers future corpora,
not just a previously named queue. **Do not request separate approval for
each such artifact.** After the existing source/license, producer, independent
consumer and deterministic package verification gates pass, publish the
`accepted-artifact/<source-id>/<identity-prefix>` release at the exact
accepted head, verify immutability, tag and asset hashes, and record the
receipt in the owning issue. Do not publish unverified, private or
license-incompatible data. This standing authorization does not cover
third-party publication, product releases, unrelated data, new paid
resources or permission changes. Catalog selection and live projection
acceptance retain their independent gates.

### Accepted-artifact release pilot

The release consumer CLI uses a private, operator-selected working directory
with four fixed regular input files: `accepted.tar.gz`, `release-receipt.json`,
`source-descriptor.json`, and `runner.json`. Invoke
`python3 /path/to/repository/scripts/consume_accepted_release.py` from that
directory with the package installed or an absolute repository `src` on
`PYTHONPATH`. No path arguments are accepted. Verified contents appear in
`verified/`, and the receipt in `verification.json`; existing receipt output
is rejected. The workspace must not have concurrent writers. Repository
workflows stage the inputs and move the verified outputs to their existing
locations. The trusted programmatic API retains explicit paths for internal
cache recovery.

The first verified durable corpus is `leanprover-community/flt-regular` under immutable tag `accepted-artifact/flt-regular/41bfa1d236ee59a8`. The release-backed canary in `.github/workflows/accepted-artifact-consumer-canary.yml` verifies the exact release and package, creates a fresh SQLite projection, reruns FLT replay, and reruns the versioned research-smoke scenario without rebuilding Lean. `.github/workflows/accepted-artifact-consumer-negative-canary.yml` proves producer drift requires rebuild and invalid release evidence fails closed.

### Statement-corpus evidence in release receipts

New deterministic release packages include an `evidence` section derived from their
already-digest-bound replay, with `declared_corpus_class` and
`proof_eligibility`. The release consumer independently derives the same fields
from the packaged replay and rejects a mismatched claim. All four declared corpus
classes are supported; a `PROOF_CORPUS` declaration without a separate trusted
Lean axiom audit remains `UNKNOWN_NOT_PROOF_EVIDENCE`. A declared
`STATEMENT_CORPUS`, `PARTIAL_PROOF_CORPUS`, or `BENCHMARK_CORPUS` can only yield
`NOT_PROOF_EVIDENCE` in this release channel. Existing v1 packages with no
`evidence` metadata remain valid but return **UNKNOWN**, never a proof verdict.
This is replay-origin classification, not independent proof/statement attestation
or permission to publish an immutable release. Existing artifact identities do
not change. Issue #34 preserves the historical evidence-class and axiom-audit
disposition; it does not impose an audit gate on search or onboarding.

### Mathlib archives cache (best effort)

The heavy producer stores only `$HOME/.cache/mathlib` download archives in GitHub Actions Cache, keyed by byte-level hashes of the source-owned `lean-toolchain` and `lake-manifest.json` and the runner OS. Persistence is skipped if pins are missing, the archive directory is empty, or its uncompressed size exceeds 750,000 KiB. The multi-GiB `.lake/packages` and `.lake/build` directories are **not** cached. `lake exe cache get` still runs and may restore or fetch dependencies; actual speedup requires a hosted cache-hit measurement and is not inferred from the static QA tests. Reuse of an already accepted source artifact through a source-free consumer is preferable to running the producer again when the producer fingerprint is unchanged. These download archives are operational acceleration, never source or proof authority.

### Efficient future corpus intake

For loading an accepted corpus into the existing GCE PostgreSQL backend, use the
[direct Actions delivery and import runbook](docs/postgres-operational-acceptance.md#operator-runbook-add-an-accepted-corpus-to-gce).

For every new corpus or producer rebuild, follow the
[producer efficiency runbook](docs/producer-efficiency.md) before selecting a
heavy build route. Prefer existing accepted artifacts, measure the necessary
source scope, and use recoverable build stages for long compilations. Native
Lake cache transfer and early extractor filtering are evidence-gated candidates,
not blanket changes to the pinned producer. Existing accepted corpora need no
rebuild merely because these optimizations were discovered.

## Lexical search modes

`"$HOME/.local/bin/repo-search" query search` defaults to `--mode discovery`: multi-term lexical search may use broad OR matching and reports such hits as `CANDIDATE`. Use `--mode evidence` when all query terms must match the same source chunk; qualifying hits report `FOUND`. Exact declaration lookup remains `FOUND` in either mode.

### Recoverable multi-corpus search

The repository-owned accepted-corpus catalog can be queried through one recoverable runtime entrypoint:

```text
./tools/repo-search multicorpus-search \
  --catalog producer/accepted-corpora.json \
  --cache-dir <path> \
  --query <text> \
  --limit 20 \
  --mode discovery
```

The command verifies accepted release evidence, rebuilds disposable SQLite/FTS5 projections when the identity-bound cache is absent or stale, and federates results without comparing raw BM25 scores across corpora. Exact matches sort before lexical candidates; other ordering uses corpus-local rank, accepted `source_id`, and stable candidate identity. The JSON result always reports the catalog digest, searched-corpus count, explicit unavailable-corpus reasons, and provenance-rich hits. A partial corpus failure is reported as `DEGRADED`; it is never silently omitted.

Full SQLite cache receipts v2 bind each projection to its selected corpus row,
release repository, projection schema and exact producer-input hashes, rather
than the whole catalog digest. An unrelated corpus addition can reuse an
unchanged v2 projection offline; current membership, artifact and logical index
verification still apply and query results still report the current catalog
digest. Legacy v1 caches remain readable for their exact catalog generation
when no v2 entry exists. They are not implicitly migrated or deleted; a new
generation may require lazy recovery of a previously v1-only corpus. The split
DuckDB graph cache and hosted query plane are unchanged.

### Current PostgreSQL and graph serving profiles

The active query plane uses the generation-pinned PostgreSQL reader and
single gateway/FDW profile described in [operational acceptance](docs/postgres-operational-acceptance.md).
Layerbase serves hosted typed context; standalone DuckDB serves local CLI
split context; Kusto serves bounded analytical reachability. MotherDuck retains historical graph projections. Turso remains an explicit
legacy lexical profile (the unconfigured development checkout defaults to it),
not a required query call or silent fallback for the installed PostgreSQL CLI
or hosted PostgreSQL MCP. See [split projection contract](docs/split-projection.md)
and [data generations](research/stateless-serving/data-generations.md).

The earlier [PostgreSQL experiment](archive/neon-postgres/README.md) is
historical, distinct from the current `research/postgres-postings` reader,
loader and CI gates. Private authenticated MCP round trips are verified
(#123/#341); remaining credential isolation and rotation qualification is
tracked in #354. The isolated Layerbase graph credential remains write-capable.

### Historical Turso/libSQL projection (operator-only, not active serving)

Accepted immutable releases remain corpus authority. A verified local SQLite/FTS5
projection can additionally be copied to Turso/libSQL so searchable state survives
loss of a workbench runtime without translating the query representation to
PostgreSQL.

Sync the full accepted catalog with one command:

```text
./tools/repo-search sync-turso-catalog \
  --catalog producer/accepted-corpora.json \
  --cache-dir <path> \
  --organization <turso-organization> \
  --group <turso-group> \
  [--platform-base-url <url>] \
  [--platform-token-env <environment-variable>]
```

This is an operator-only materialization command, not a prerequisite for
queries over an already selected catalog. For selected split entries it
materializes only the pinned search projection (see the [split contract](docs/split-projection.md)).
For full entries, the command reuses the normal accepted-release verification and local projection
cache, creates missing Turso databases with `seed.type=database_upload`, uploads
the exact prepared SQLite file, verifies artifact identity, table/FTS counts,
SQLite integrity and page geometry, then enables delete protection. Existing
matching databases return `REUSED`; default database names are bound to the
accepted artifact identity so a newly accepted revision is published beside the
old immutable query copy rather than overwriting it. An identity or projection
mismatch fails closed. The JSON envelope reports every accepted corpus and explicit failures, so
a partial sync is `DEGRADED`, never silently complete.

`materialize-turso` provides the single-corpus path for full entries only;
selected split entries require the explicit split materializer. Direct Turso API
use supplies a platform token through an environment variable, never a command
argument. A credential-injecting provider proxy may instead be selected with
`--platform-base-url` and no local platform token. Turso is a derived query copy:
it does not replace immutable accepted releases or the versioned accepted-corpus
catalog.

For generation-scoped cloud resource ownership, retention and verified cleanup,
follow [cloud resource housekeeping](docs/cloud-resource-housekeeping.md).

### Read-only hosted search from the governed workbench

The same accepted catalog and retrieval logic can query the existing Turso
projections without downloading or rebuilding local SQLite files:

```text
./tools/repo-search turso-search \
  --catalog producer/accepted-corpora.json \
  --organization <turso-organization> \
  --platform-base-url <governed-platform-proxy> \
  --query <text> --limit 20 --mode discovery
```

The workbench resolves identity-bound database names, obtains short-lived
read-only tokens and checks the accepted artifact identity before querying.
Both Git and archive projection schemas use the existing provenance reader.
Results use the same federated ranking, evidence/discovery semantics and explicit
partial-coverage envelope as local search. Query length is 1–512 characters and
result limit 1–50. No caller SQL, materialization, database writes or Lean build.
The platform proxy is a governed workbench credential, not an agent-facing
credential. This command is not yet the private MCP frontend in #123; that
frontend must have separately provisioned restricted credentials and verified
client/auth transport. Graph operations use `turso-graph` with the same catalog/organization/proxy,
`--source-id`, `--operation deps|rdeps|path|context`, `--name`, and `--depth`.
For a path, also supply `--target`. Traversal has an explicit examined-edge
budget (`--max-edges`, 1–500); context additionally caps that budget at 50 and
source text at `--token-budget` (1–4000 estimated tokens). For a single
long declaration, explicit CLI `context --depth 0 --token-budget 6000`
permits up to 8192 estimated tokens, without expanding the graph or changing
the default budget. Path-context, evidence packets and hosted MCP defaults
retain their existing limits. Corpus coverage plans may explicitly request
`root_context_token_budget` (4001–8192) for such a witness: independent
depth-one graph evidence remains required, and the complete returned source
range and digest must match the immutable recovered artifact. An exhausted graph
budget returns `DEGRADED`, not a complete graph or a definitive no-path result.
Context retains its deterministic whole-chunk prefix within the estimated
text budget. `omitted_chunks` lists budget-excluded chunks with source identity,
line range and individual token estimate, but no text; `missing_source` lists
declarations without a bound source chunk. Either makes context `DEGRADED`
even when its dependency graph is complete. The graph's
`complete_within_scope` is unchanged. `path-context` preserves the same
target context metadata and the independent path result.
Results bind the accepted source and artifact; no cross-corpus edge inference.

## Compiled-reference preview (not an accepted corpus)

For a verified `olean-export deps` pilot, `scripts/build_olean_preview.py`
consumes the original ZIP with an independently obtained SHA-256, validates its
member hashes and source/producer pins, reads the exact Git commit's source
blobs, and builds the ordinary Repo Search artifact and SQLite projection.
Run the script with `PYTHONPATH=src` and `--help` for the explicit inputs.
Use ordinary `search`, `deps`, `rdeps`, `path` and `context` on its index;
no Lean build or service deployment is needed for querying.

`COMPILED_REFERENCE` / `compiled_reference` denotes the upstream combined
compiled-reference relation, not an elaborated type or proof-value dependency.
The current one-node-per-name representation excludes all ambiguous name
occurrences from the graph; it never arbitrarily chooses a module. Raw
occurrences remain in the original verified pilot ZIP; the separate preview
receipt records the omissions and coverage. Source chunks remain searchable. Preview source associations are reciprocal
unique lexical candidates within the module, including competition from
graph-omitted names; they are not elaborated declaration ranges. Ambiguous
candidates remain unbound, and exact/context retrieval does not guess a source
location for an unbound node.
Unresolved references include references outside the emitted graph and must not
be interpreted as missing mathematical declarations. The preview producer
cannot claim authoritative source acceptance. Graph results always have
`complete_within_scope=false` and CLI status `DEGRADED`, even when a path is
found. It is not registered in the accepted catalog or published as a release.

Large CLI graph scopes are summarized to 32 displayed entries, with explicit
truncation, the original count, and SHA-256 of the canonical full module list.
The exact scope remains in the artifact/projection; the graph's actual
completeness signal is independent of display truncation.

## Live research smoke

After significant corpus acceptance, Repository Search can run a bounded versioned research-smoke panel on fresh hosted consumers, including release-backed consumers when the producer fingerprint is unchanged. Smoke scenarios ask for evidence classes and record grounded observations; they do not encode a desired mathematical conclusion.

Current v0 scenarios live under `qa/research-smoke/`. Search probes explicitly declare `query_mode`: broad `discovery` results remain candidate signals, while promotion-relevant target probes use `evidence` mode before they can contribute `FOUND_USEFUL_STRUCTURE`. Each run emits `theseus.repo-search-research-smoke-receipt.v1` with exact tool/artifact identity, probe evidence, observed states, regression flags, and `scientific_authority = NONE`.

After accepting a new corpus, select only relevant scenarios from `qa/research-smoke/` and run them on that corpus's fresh projection with `scripts/run_research_smoke.py`; do not run the full corpus producer matrix just for the smoke. The versioned `annals-marton-seam-v0.json` links to [Math #56](https://github.com/TeaShaman-cyber/theseus-math-research-lab/issues/56). Its first live source-specific [experimental hosted run #37768026926](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/actions/runs/37768026926) passed producer, source-free fresh consumer and research smoke on exact head `54cdadd8c336ecb2d359cf01d0872751b634a63d`, yielding `CORPUS_BOUNDARY`, `scientific_authority=NONE`. The Actions artifact is **transient**, not an immutable accepted-artifact release. Onboarding it to `main` does not itself publish a durable release or prove Marton. For unchanged producer fingerprints, reuse an existing accepted artifact on a source-free consumer rather than rerun the full producer matrix. An absent mathematical bridge is not a smoke regression.

Smoke dispositions are non-blocking evidence states, not mathematical verdicts. `regression_detected` records loss of a previously demonstrated capability without converting the smoke layer into scientific acceptance authority.

### Static workflow and shell checks

The normal `tools/dev/check` parses every POSIX endpoint in `tools/ci/` and
`tools/dev/` using `sh -n`. The hosted Workflow and shell analysis job runs
digest-pinned jactionlint, zizmor and ShellCheck. With the versions pinned in
`.github/workflows/workflow-lint.yml` installed on PATH, the same analysis can
run locally:

```sh
jactionlint --no-online
zizmor --offline --no-config --strict-collection .github/workflows
shellcheck tools/ci/* tools/dev/*
```

These tools replace generic syntax checks and add workflow correctness and
security diagnostics. Concurrency findings remain warnings: cancellation
policy for existing acceptance runs is not changed by linting. Keep
project-specific tests for exact workflow pins, accepted corpus matrices,
provenance, fail-closed behavior and producer/consumer phase boundaries.
The lint job does not change branch protection or accepted corpus policy.

### JSON lint

The hosted static analysis job also uses standalone Biome 2.6.6 with the
repository-specific `biome.json` profile based on Session Search
(`89a261a1092fd693b3ae95d05e69d1ed6fef037b`). No Node.js dependencies are
required. The JSON-only profile explicitly disallows comments and trailing
commas, empty keys, scalar roots and duplicate keys. Three individually
enabled nursery rules reject unsafe interoperation values (including integers
outside the IEEE-754 safe range), non-NFC object keys and a leading UTF-8 BOM.
These are policies for checked-in configuration/evidence JSON, not constraints
on arbitrary mathematical corpus data. Formatter and assist are disabled;
no blanket nursery preset or automatic rewriting is enabled. Review these
experimental rules when upgrading the pinned Biome version. On local Linux
x86_64, run `./tools/dev/install-biome` once to populate the digest-pinned
shared cache under `~/.cache/biome/2.6.6` (honors XDG_CACHE_HOME).
The canonical dev check verifies and selects this cache independently of PATH,
with no download during QA; an invalid cache fails rather than falling back.
Other platforms can use the pinned version on PATH. Run `tools/ci/json-lint`
directly with that version of Biome on PATH. It
checks all tracked JSON, treats warnings (including files skipped for size)
as failures, and does not reformat or modify files. The local dev check uses
this endpoint when Biome is installed; otherwise its original basic
fixture-syntax check remains available without additional dependencies.
The hosted job always executes the full Biome check.

Static lint is not runtime validation: Biome 2.6.6 misses equivalent
escaped object keys (for example `"a"` and `"\u0061"`). Keep strict runtime
parsing, provenance and domain-invariant tests. JSONL and downloaded corpus
artifacts are not part of this tracked-JSON lint scope.

## Unified agent query CLI (read-only)

Research consumers on the governed exe.dev workbench use only the installed
`"$HOME/.local/bin/repo-search"` launcher. At the start or resumption of an
extended CLI query batch, run `"$HOME/.local/bin/repo-search" query freshness`
and require exit zero and `CURRENT` before querying with that same launcher.
Use `query startup` for the offline architecture and catalog map; `query
capabilities` lists supported operations and `query OP --help` gives exact
arguments. These commands do not verify provider availability. Relative
`./tools/repo-search` is for deliberate development or pinned replay in a
specified checkout, not a substitute consumer route. See the [operator
runbook](docs/workbench-freshness.md).

Choose the operation by research intent:

| Intent | Operation |
| --- | --- |
| Orientation, catalog identity, accepted source IDs | `startup`, `capabilities`, `corpora` |
| Structural discovery plus source context | `discover` |
| Text or declaration lookup only | `search` |
| Graph discovery without source context; customize expansion or group hits | `graph-search` |
| Explore a known declaration in one or all corpora | `reach`, `reach-all` |
| Typed dependencies, uses, path, source context | `deps`, `rdeps`, `path`, `context` |
| Bounded path and exact target source together | `path-context` |
| Rank known candidate branches toward a known target | `rank-branches` |
| Reversible graph paths plus target source | `evidence-packet` |
| Select whole paths under an explicit objective and byte budget | `select-evidence` |
| Find cross-corpus short-name overlap | `overlap` |

Do not choose exact-target operations before obtaining the necessary corpus
and declaration IDs. They are not automatic follow-ups for every search.

The installed workbench launcher supplies its authorized profile. Only for a
deliberate development checkout or pinned replay, configure the authorized
connection profile once:

```sh
export REPO_SEARCH_TURSO_ORGANIZATION='<your organization>'
export REPO_SEARCH_TURSO_PLATFORM_URL=https://turso.int.exe.xyz
export REPO_SEARCH_KUSTO_CLUSTER='https://<cluster>.<region>.kusto.windows.net'
export REPO_SEARCH_KUSTO_DATABASE='<database>'
```

Kusto configuration is needed for `discover`, `graph-search` and
`reach/reach-all`; authentication uses the governed az-owner wrapper. Split
graph contexts also require native DuckDB (set `REPO_SEARCH_DUCKDB` or
`query --duckdb PATH` if needed). The read-only query path does not need
MotherDuck credentials. The proxy example is specific to an authorized
exe.dev workbench with the Turso integration attached. The launcher defaults to the checked-out accepted
catalog; override with `REPO_SEARCH_CATALOG`. Other environments can configure
the official API URL and `REPO_SEARCH_TURSO_TOKEN_ENV` (the **name** of an
environment variable containing a platform token). Do not paste tokens into
arguments, logs or source. This workbench route is not an agent-facing
credential boundary for untrusted remote clients.

```sh
"$HOME/.local/bin/repo-search" query freshness &&
  "$HOME/.local/bin/repo-search" query startup &&
  "$HOME/.local/bin/repo-search" query capabilities &&
  "$HOME/.local/bin/repo-search" query corpora &&
  "$HOME/.local/bin/repo-search" query discover 'permutation' --source clrs-lean &&
  "$HOME/.local/bin/repo-search" query graph-search 'spectral measure' --limit 5 --depth 2 &&
  "$HOME/.local/bin/repo-search" query search 'spectral measure' --limit 5 &&
  "$HOME/.local/bin/repo-search" query search 'coeffMoments_atV' --source zeta23 &&
  "$HOME/.local/bin/repo-search" query deps zeta23 Zeta23.XiPrime.coeffMoments_atV &&
  "$HOME/.local/bin/repo-search" query rdeps zeta23 Zeta23.XiPrime.GzMoments &&
  "$HOME/.local/bin/repo-search" query path zeta23 Zeta23.XiPrime.coeffMoments_atV Zeta23.XiPrime.CoeffMoments &&
  "$HOME/.local/bin/repo-search" query context zeta23 Zeta23.XiPrime.coeffMoments_atV --token-budget 2000
```

**Workbench freshness (#374).** The offline startup receipt identifies the
executing checkout and its ordinary Git cleanliness; it never claims remote
freshness. Before using the installed CLI as an independent comparison
surface, run `"$HOME/.local/bin/repo-search" query freshness`. This explicit read-only check
observes canonical GitHub main, compares the checkout revision and selected
logical catalog digest with that commit, and exits zero only for `CURRENT`.
`STALE` identifies observed drift; `UNKNOWN` means verification was not
possible. Neither status is a backend availability check. Do not refresh
code or silently substitute another catalog during a query. The check is
a point-in-time observation of a trusted worktree, not a cryptographic
attestation of the process or a guarantee against concurrent updates.

All results are JSON. Search hits carry accepted artifact identities alongside
source IDs and provenance. `corpora` lists the catalog, not live availability;
search reports unavailable corpora and distinguishes partial coverage from
zero hits. `--source` restricts search to one accepted corpus without changing
the catalog identity. Single-corpus graph operations name a corpus; federated graph queries preserve
each corpus identity and do not infer cross-corpus edges.
Use the existing `discovery` (OR) or `evidence` (AND) search mode.
Search text is bounded to 1–512 characters; `search` limit is 1–50
(default 10), `graph-search` limit is 1–10 (default 5), depth 1–3
(default 2), graph-limit 1–50 (default 30). Typed graph operations accept
depth 0–5, max-edges 1–500; context caps traversal at 50 examined edges
and uses 1–4000 estimated source tokens.
A successful process exit does not imply a complete result: inspect `status`
and coverage fields. Profile flags may precede the operation, for example
`query --catalog /path/catalog.json corpora`.

The installed PostgreSQL CLI and hosted MCP use PostgreSQL read-only
lexical/source queries; an unconfigured development checkout defaults to
the legacy Turso profile. Local SQLite commands remain available. Kusto
executes reachability and structural discovery. Typed split graph operations
use the selected compact graph profile (Layerbase or local DuckDB) with the selected lexical profile for metadata/text;
the hosted MCP uses Layerbase for those graph frontiers. MotherDuck retains
verified historical split graphs, not warm query results. Private MCP and authenticated feedback journal are operational
(#123, #162); remaining trace/credential qualification is separate. Optional
lexical grouping (#159) is already available for search and graph-search.

### Bounded discovery: one call, inspect every stage

`discover QUERY` uses forward graph-search at limit 5, depth 2, graph-limit
30. In discovery mode it ranks bounded candidates by existing literal
coverage, groups equal text while retaining occurrence provenance, and
automatically expands only graph-bound exact or full literal matches.
Partial matches remain visible as lexical candidates; `graph_skipped`
and `context_skipped` report omitted partial-match enrichment explicitly.
This is not semantic relevance or proof certification. Evidence mode retains
the existing ungrouped all-term/exact route. `--source ID` and
`--mode discovery|evidence` are optional. `--context-limit 1|2` defaults to 2;
each context has depth 1, max-edges 30 and 1000 estimated source tokens.
For exploratory expansion of partial hits, different bounds or reverse graph
discovery, call `graph-search` and `context` explicitly. There is no
automatic retry.

```sh
"$HOME/.local/bin/repo-search" query discover 'integral_cell' --source zeta23 --mode evidence --context-limit 1
```

Read the JSON in this order:

- `discovery`: the bounded graph-search payload, including
  `lexical_status`, `graph_status`, `searched_corpora`, `unavailable_corpora`,
  hits and exact provenance. `NOT_RUN` means graph expansion did not run.
- `contexts`: each selected pair has its own status and `evidence` or failure
  information; inspect `chunks`, `omitted_chunks` and `missing_source` within
  evidence. Context with mismatched identity is rejected.
- `omitted_exact` lists exact pairs outside the context budget; `unbound_hits`
  counts hits without valid exact bindings. Do not equate omission with absence.
- Top-level `status` summarizes the bounded response, not mathematical truth.
  `FOUND` is retrieval evidence, `CANDIDATE` is a weaker discovery match,
  `DEGRADED` is partial retrieval or context coverage, `UNKNOWN` is no
  witnessed result within the executed scope, and `UNAVAILABLE` indicates
  unavailable evidence. `BLOCKED` means a precondition or identity check failed.
  A successful exit may still carry degraded or blocked evidence; inspect the
  JSON, including individual failure codes. Nonzero exits can emit structured
  errors on stderr (argument parsing may emit usage text instead).

### Kusto graph analytics in the same CLI

On the authorized exe.dev workbench configure the existing ADX cluster and
database in the same environment profile:

```sh
export REPO_SEARCH_KUSTO_CLUSTER='https://<cluster>.<region>.kusto.windows.net'
export REPO_SEARCH_KUSTO_DATABASE=repository_search
"$HOME/.local/bin/repo-search" query reach zeta23 Zeta23.XiPrime.coeffMoments_atV --depth 3 --limit 100
"$HOME/.local/bin/repo-search" query reach zeta23 Zeta23.XiPrime.coeffMoments_atV --reverse
"$HOME/.local/bin/repo-search" query reach-all Zeta23.XiPrime.coeffMoments_atV --depth 2
"$HOME/.local/bin/repo-search" query graph-search finite --limit 9 --depth 2 --graph-limit 30
```

Use the exact declaration ID from search. Reach returns unique reachable
declarations and their shortest distance (excluding the root), with depth
1–3 and limit 1–500. It uses ADX graph-match, not a client-side walk.
The result carries accepted artifact identity, revision, root modules and dependency
boundary; result completeness is limited to that indexed graph and depth.
It does not certify a proof. Existing deps/rdeps/path/context still return
typed evidence via the selected lexical backend and compact graph profile. ADX uses the governed az-owner workbench wrapper;
this is not a least-privilege external serving credential.

`reach-all` checks the exact declaration across the entire accepted catalog and
returns independent per-corpus results (limit is per corpus).
`graph-search` performs federated retrieval through the selected lexical profile
(PostgreSQL for the installed CLI and hosted MCP, Turso only for the legacy
profile), followed by native Kusto
reachability for distinct declaration occurrences selected by lexical Top-K.
Its separate lexical and graph coverage/status fields distinguish unavailable
corpora, missing roots, lexical-only hits without a declaration ID, and
truncated neighborhoods. Graph expansion is not exhaustive over every lexical
match; at most ten seeds, 1–50 graph nodes per seed. Equal names are never
merged between artifacts. No synthetic inter-corpus edges are introduced.

Corpora without a verified selected ADX projection fail explicitly;
there is no silent backend switch. An identity-specific ready table is
written only after exact row parity with the accepted local projection.
The v2 ready metadata preserves Git/archive provenance and module scope.
The read-only query checks the ready record, artifact identity and current
row counts (not a full content audit on every request). For materialization,
verify the immutable release, rebuild and verify its projection with the
existing consumer, record resource ownership in an Issue, then use
`scripts/materialize_kusto_graph.py` with the independently established
projection fingerprint. Small accepted graphs use bounded inline ingestion.
Larger graphs use gzip streaming after a table-scoped schema-cache refresh
with explicit successful readback; a rejected empty batch can fall back to
inline ingestion. No ambiguous write is automatically replayed. Do not overwrite existing tables; reconcile
an interrupted materialization before retry. The explicit reconciliation modes
`--resume-empty` and `--verify-existing` require confirmed ownership and
respectively empty or exactly matching graph tables. The ready record is not corpus
authority. No new cluster or database is required.

### Cross-corpus overlap and noise filtering

```sh
"$HOME/.local/bin/repo-search" query overlap --limit 20
"$HOME/.local/bin/repo-search" query overlap --raw --limit 20
```

This read-only Turso catalog scan groups **short declaration names**, not
mathematically equivalent statements. By default it considers theorem
occurrences and filters likely generated Lean theorems only when a known
generated suffix, compatible parent kind, and missing recorded source location
agree. This is a conservative heuristic, not an authoritative generated flag.
Uncorroborated names remain visible and are flagged as possible generated names.
The raw mode retains all node kinds and occurrences. Filtering precedes grouping
and result limits; no source or graph rows are changed. Exact lookup, normal
lexical search and graph traversal retain their original behavior.

The response includes total scanned nodes, suppression counts over the whole
scan, raw and filtered cross-corpus counts, per-corpus coverage and bounded
occurrence provenance. Groups and occurrence lists can be truncated separately.
Each corpus scan is bounded to 100,000 nodes; an unavailable or oversized corpus
is reported rather than counted as a successful empty result. The result does
not include external Mathlib dependencies or establish semantic equivalence.

### Bounded federated execution

Hosted lexical search and Kusto reach-all/graph seed expansion execute
independent reads concurrently (four workers per operation by default,
bounded to 1–8 at the Python API). Workers do not change the catalog,
query bounds, local ranking, global Top-K, evidence grade or availability
semantics. Results merge in catalog/seed order, not completion order.
One worker is available for serial comparison. No automatic retries or
provider fallback are introduced. This is a per-operation bound, not an
account-wide rate limiter; a future shared serving frontend must govern
aggregate concurrency independently. Local SQLite federation remains serial.

### Experimental federated coverage ranking (#303)

`"$HOME/.local/bin/repo-search" query search 'Monotone LipschitzWith' --limit 5 --ranking coverage`
opts into common query-term coverage before global Top-K and optional grouping.
Discovery only; the default `local-rank`, evidence mode, exact matches and graph
operations retain their existing contract. The candidate budget per corpus is
at least 20, at most 50, and never smaller than the existing flat or grouped
budget. The response reports the actual configured budget and ranking method.
Distinct case-folded query words are matched as literal FTS5 terms or phrases
against each returned candidate's equally case-folded hint and text using a disposable
in-memory index. Higher coverage wins; ties retain the existing order.
No raw BM25 comparisons across shards, persistent index, semantic inference
or change to source identities. Coverage is bounded by the retrieved candidates,
not a relevance or completeness guarantee. This may read more rows than the
default; use the default mode to avoid the extra work.

### Read a fixed search result in pages (#159)

Capture an explicit bounded snapshot once, then read pages locally:

```sh
"$HOME/.local/bin/repo-search" query search 'Monotone LipschitzWith' --ranking coverage --candidate-budget 50 --limit 10 --snapshot snapshot.json
"$HOME/.local/bin/repo-search" query search-page snapshot.json
"$HOME/.local/bin/repo-search" query search-page snapshot.json --cursor NEXT_CURSOR
```

Replace NEXT_CURSOR with the exact returned pagination.next_cursor.
The search budget is per corpus (1..50); limit is the fixed page size (1..50).
Exact-text grouping, if requested, occurs across the entire captured roster
before pagination. Every occurrence stays with its group. The snapshot
contains the original full source evidence and query, catalog, ranking and
coverage metadata. It is an explicit local file, mode 0600, max 32 MiB and
10000 candidate slots; never overwrites a file. Delete it when no longer
needed. Continuation reads the fixed roster, not the live catalog or Turso.
Cursor includes the snapshot digest and offset, not authorization or a
signature. It is intended for a trusted local file, not a shared service.
A later page never claims freshly checked corpus availability. Exhausted
means only the captured roster ended, not that every matching theorem has
been found. The ordinary search, graph and MCP contracts are unchanged.

### Experimental grouped research results (#159)

`"$HOME/.local/bin/repo-search" query graph-search 'entropy' --limit 5 --grouped` (also available
for `query search`) groups identical nonempty lexical text before global Top-K.
By default it considers up to `min(50, 3 * limit)` ranked candidates per corpus (the opt-in coverage ranking uses its reported larger budget); this is
not exhaustive occurrence recall. Group order is the first ranked occurrence;
for graph discovery a graph-bound occurrence is preferred as representative
within each group. Exact declaration hits and textless hits stay separate.
The `hits` array contains representatives and each corresponding `groups` entry
contains every observed occurrence for that returned group, without repeated
text. `grouping.occurrence_encoding = representative_delta_v1`: pair `groups[i]`
with `hits[i]` (by position, not candidate ID). For each occurrence, copy the
representative's fields except `text`, remove any keys listed in `omit`, then
apply `overrides`. An empty `overrides` denotes the representative metadata.
This is lossless, including explicit nulls versus absent keys. The group text
is `hits[i].text`. `grouping` reports candidate and group counts including
omitted groups.
The representative is only presentation context: graph expansion covers that
occurrence only, not other members. Same text does not establish same theorem,
proof, dependency graph or source authority. Use occurrence-specific `context`
or `reach` to inspect other origins. Flat results remain the default/rollback
route. No changes to stored artifacts, FTS scoring, or accepted graph evidence.


### Explicit path and target evidence (#263)

```sh
"$HOME/.local/bin/repo-search" query path-context poincare-proof-endpoints PoincareMT.topologicalPoincareSkeleton PoincareMT.m75SmoothPoincare --token-budget 1000
```

For a known pair of exact declaration names (optionally prefixed by `lean:`),
this combines the existing bounded path operation with source context at depth
zero in one connection and one agent-facing invocation. It does not retrieve
the target's neighboring declarations or infer new mathematical relationships.
The two responses share the `identity` envelope; `path` and `context` preserve
their own statuses and evidence. Bounds are explicit. A missing target source
chunk or partial traversal is DEGRADED; a complete bounded path miss with
target evidence is UNKNOWN, never global mathematical independence.
Use `context` separately if a neighborhood is needed. Existing operations and
default discovery behavior remain unchanged. No model or additional backend.


### Retained declaration audit selection (bounded pilot)

After workbench freshness succeeds, pass the exact source, artifact and revision
from the retrieved context. No graph or lexical backend calls are made here.

```sh
"$HOME/.local/bin/repo-search" query select-proofs nikolaou-proof-space --artifact 15f44f717861a3e22e1dba781f3285ec5f7e90f210ab0f79f4f7656d024cae5b --revision c8c2fcf8df475c804a4940b0325832962e6f2737 --candidate lean:PD.Gauss.I
```

The reviewed audits cover all 30 Nikolaou and 216 Theseus Digamma theorem nodes and the Marton statement. Other declarations
remain UNKNOWN. This selects research evidence relative to the explicit
standard axiom baseline and historical observed environment; it does not
certify a new proof or alter search or graph results.
The versioned [reviewed audit registry and intake procedure](qa/evidence/accepted-axiom-coverage-v0/README.md#registering-further-reviewed-batches)
allow additional disjoint, independently verified batches without editing the selector.

### Symbolic evidence helpers: exact candidates and explicit budgets

Use these when the corpus, target and candidate declarations are known.
The examples below use exact CLRS declaration IDs; substitute IDs retrieved
from your own corpus. All three commands require the `lean:` prefix on the
target and each repeatable `--candidate`, in the same accepted corpus.

```sh
"$HOME/.local/bin/repo-search" query rank-branches clrs-lean lean:CLRS.Chapter22.Graph.kahnAux_sound --candidate lean:CLRS.Chapter22.Graph.topologicalSort_isTopologicalOrder
"$HOME/.local/bin/repo-search" query evidence-packet clrs-lean lean:CLRS.Chapter22.Graph.kahnAux_sound --candidate lean:CLRS.Chapter22.Graph.topologicalSort_isTopologicalOrder
"$HOME/.local/bin/repo-search" query select-evidence clrs-lean lean:CLRS.Chapter22.Graph.kahnAux_sound --candidate lean:CLRS.Chapter22.Graph.topologicalSort_isTopologicalOrder --objective edges --algorithm exact
```

- **rank-branches**: ranks witnessed elaborated value-dependency paths by
  distance then exact ID. Inspect `ranked`, `unwitnessed`, `distance_kind`
  and `complete_within_scope`. Partial distances are upper bounds, and a
  missing witness is not global independence. Accepts 1–32 distinct
  candidates, depth 0–5 (default 3), max-edges 1–500 (default 200).
- **evidence-packet**: combines the same ranking and depth-zero target
  source in a reversible representation with `shared`, `ranking`,
  `context` and interned `edges`. Each ranked path holds integer indices
  into the edge table. Restore shared fields and expand the references to
  reconstruct the original results. It blocks instead of truncating an
  oversized packet.
- **select-evidence**: chooses whole witnessed paths under a caller-selected
  structural objective: `edges` (distinct complete edges), `paths` (number
  of retained paths) or `entrances` (distinct final edges into the target).
  `--algorithm exact` enumerates witnessed subsets (1–12 requested candidates);
  `greedy` uses positive marginal gain per added byte (1–32), with no optimality
  guarantee. Inspect `selection_status`, `metrics`, `omitted_candidates`,
  `optimality` and the nested packet's original retrieval statuses. A partial
  selection is DEGRADED; unwitnessed candidates remain separate.

Both packet operations accept `--token-budget` 1–4000 estimated source tokens
(default 4000) and `--max-bytes` 1–262144 canonical compact UTF-8 JSON bytes
(default 32768, excluding the terminal newline). Selection applies its byte
limit to the entire outer envelope; an oversized empty envelope blocks.
These operations do not claim semantic relevance, proof certification or
model-token precision. The authoritative requirements are the
[ranking](specs/helper/graph-ranking/spec.md),
[packet](specs/helper/evidence-packet/spec.md) and
[selection](specs/helper/evidence-selection/spec.md) specs.
