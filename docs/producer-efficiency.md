# Producer efficiency for future corpora

Applies to new corpus intake and producer rebuilds. See [Issue #8](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/8) and the [producer boundary](superpowers/specs/2026-09-16-repository-lens-design.md#producer-boundary). This runbook changes preparation and recovery decisions, not source authority, corpus scope, acceptance, or release permission.

## Default intake sequence

1. Check for an existing accepted artifact with the complete current producer fingerprint. Reuse it through a fresh source-free consumer if valid. Do not rebuild unaffected corpora.
2. Pin the source revision, subdirectory, toolchain, dependency lock, extractor and intended roots. Inspect actual imports and tracked source counts. Where lexical scope is excessive, evaluate descriptor-supported exclusions; retain every required graph module and explicitly record coverage. Do not silently shrink research scope.
3. Measure dependency preparation, compilation, extraction, normalization and replay separately. Record wall time, peak RSS where available, disk space, artifact sizes, and the last completed stage. Use a small representative cold/warm probe before a long or unfamiliar run.
4. Use GitHub Actions for reproducible producer and independent consumer acceptance. For interactive heavy diagnosis, reuse an existing authorized Codespace; exe.dev and MarcoPolo are orchestration and bounded-check surfaces, not heavy build hosts. Inspect actual available resources first. Codespaces temporary storage can disappear on stop: persist compact evidence/checkpoints outside it and verify readback before stopping. Do not assume a fixed disk size or create a larger paid machine without authorization.
5. When measured compilation approaches runner limits, split at completed, dependency-valid module targets. Preserve the actual completed output; do not rely on interrupting Lake at a timer boundary. Save exact raw extraction before normalization, and normalized output before replay. On failure resume from the latest compatible verified checkpoint, not from zero. Keep owner, source identity, hashes, retention and cleanup disposition in the covering issue.
6. Finish the exact endpoint build and pinned extraction; run canonical QA and independent fresh source-free acceptance. A checkpoint, cache hit, or pilot is not an accepted corpus. Release and catalog selection retain their existing gates. Before selecting or replacing a corpus, follow the [coverage acceptance gate](corpus-coverage.md). Exact projection parity alone is insufficient.

7. Persist the verified package in GitHub Immutable Releases under the
   [standing owner authorization](../README.md#durable-artifact-storage).
   No per-corpus approval is needed. Verify immutable tag, exact assets and
   receipt; keep catalog selection and live serving acceptance separate.

## Optimization decisions and evidence

| Technique | Current status | Conditions for use |
| --- | --- | --- |
| Exact-lock compressed Mathlib download cache | Existing default | Preserve exact pins, bounded persistence and Mathlib's own restore/validation. Measure hit benefits. |
| Completed module-group checkpoints | Verified at Poincare scale | Bound source, lock, toolchain, workflow head/run/stage, archive digest and retention. Verify restore, then require full endpoint build. Keep the generic workflow unchanged until a separately reviewed reusable route is ready. |
| Native Lake output cache | Candidate, small pilot verified | Probe exact Lake version and supported cache commands. Measure larger sample and restore on a fresh runner before relying on it for long builds. |
| Early extractor filtering | Candidate, small parity verified | Preserve graph semantics and compare against pinned baseline on representative corpora before changing any extractor pin. |

### Native Lake cache pilot

On Lean 4.33.1 with Poincare source at `62db01af9388dc1d9b56b66d6674f4c09b2318a2`, the interactive pilot used `LAKE_ARTIFACT_CACHE=true`, `lake build <targets> -o outputs.jsonl`, and `lake cache stage outputs.jsonl <dir>`. Restore used a new local cache and build directory, `lake cache unstage <dir>`, `LAKE_RESTORE_ARTIFACTS=true`, and `lake --no-build build <targets>`. Five .olean SHA-256 values matched, including in a relocated checkout with shared pinned dependencies. The staged payload was 35,512 bytes versus 866,769 bytes for the comparison compressed build directory; warm restore took 9.7–10.1 seconds. The local cache itself had 6.5 GiB apparent size due to dependencies.

Before wider deployment: verify cache payload and mapping integrity with cryptographic member hashes and exact source, dependency lock, toolchain, platform, build configuration and producer-run provenance. Reject mismatches and untrusted cache inputs. Demonstrate fresh-runner restore with independently prepared pinned dependencies, no recompilation of restored targets, required on-disk artifacts for extraction, and equal graph output. Measure total staging/transfer/restore cost and disk usage on a representative larger group. Lake's internal cache identifiers alone are not cryptographic authority. Do not enable remote publication or broad shared caches by default.

### Early extractor filtering pilot

Pinned LeanDepViz built an entire imported environment graph before discarding out-of-scope nodes. A separate prototype applied the existing module predicate before collecting nodes and edges while retaining the final edge filter and keep-all behavior. On the small Poincare Statement sample, the original and relocated baseline and prototype produced byte-identical JSON (3 nodes, 2 edges; SHA-256 `c4118b5d757f23d6c566eab498474e69bc730ff189d702740209b7db212a98e9`). Prototype elapsed 107.05 s, peak RSS 8,240,520 KiB; baseline was still running at 201 s with observed RSS 9,790,060 KiB. Baseline total elapsed/peak were not measured.

Before changing the pinned extractor: establish differential parity on larger real graphs and fixtures covering explicit include prefixes, keep-all, internal declarations, edge endpoints, metadata/axioms, and deterministic ordering. Compare raw and normalized graph content and replay outcomes, with resource measurements. Any changed extractor identity requires normal producer-affecting acceptance and a distinct fingerprint; never relabel an old accepted artifact. No theorem audit or proof verdict is implied.

## Evidence and decision record

- [Matrix #189](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/189): bounded lexical scope and independent consumer acceptance.
- [Poincare interactive results #102](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/102#issuecomment-7220306221): sample cache and extractor comparison, retained evidence.
- [Poincare stage run 46010142690](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/actions/runs/46010142690): two completed groups and verified restores, third group in progress as of 2026-11-27. First two checkpoint ZIP sizes 305,154,391 and 650,131,307 bytes. Final corpus acceptance is not implied.
- [Issue #8](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/8) tracks general performance follow-up. Record the chosen route, measurements, any exception, and final disposition in the relevant intake issue.


## Git sources with multiple Lake library source directories (#248)

Opt in to native module path resolution with `producer_guard.py extract-source
--lake-module-paths` (place the flag before the extraction command separator).
This uses the verified project's Lake `:lean` query, not suffix discovery.
Every normalized graph module must map to exactly one tracked regular file
inside the pinned source root. The v5 raw-graph receipt binds this map alongside
the existing source, producer, scope and graph hash. The source-free consumer
recomputes declaration bindings using the receipt and source chunks. Missing
or ambiguous declaration locations stay unbound; exact, lexical and context
retrieval must not guess a declaration location. Full and split projection
fingerprints include the new binding policy only for v5 artifacts. Existing
v2/v3/v4 receipts and accepted projections keep their original behavior.
Archive-authority sources and sharded extraction are not enabled for this
opt-in. See #248 for native fixture and compatibility evidence.

## Resumable native graph shards (#8)

For a Git project using native Lake source paths, the reusable
`lean-native-shard-producer.yml` workflow accepts a versioned
`producer/pilots/*.json` plan. The plan reader accepts Git project roots and validated project subdirectories;
the worker resolves the exact source root inside the pinned checkout and
merge rejects checkpoints with a different source subdirectory. Actual source
shape qualification still requires a successful hosted extraction. Archive
authority remains unsupported. The first group is a real extraction pilot,
not just an extractor compilation test. Only after its success does the
workflow fan out the remaining independently built root groups (at most four
concurrent workers). Each completed worker uploads only graph metadata,
its exact native source-path receipt and planned import roots. GitHub's
failed-job rerun reuses successful job artifacts in the same run while they
remain available. A failed worker can still require rebuilding its own group.
The fresh merge job requires every planned checkpoint, exact producer and
source pins, equal observed toolchain, and consistent module ownership and
native paths. Missing or conflicting checkpoints fail closed.

A canonical v6 receipt is emitted only when every descriptor root is
explicitly covered by a planned import root. Otherwise the output is a
non-consumable pilot receipt, even if every planned job succeeds. A
future dependency-closure proof can allow equivalent decompositions;
without that proof, coverage is deliberately conservative.
The v6 receipt records the sharded provenance and uses the same native
source-binding policy as v5; existing v2/v4/v5 artifacts are unchanged.
This is an extraction/recovery route, not automatic corpus acceptance:
the planned roots must independently cover the intended full library and
all required witnesses before selection. The CLRS two-group plan is an
explicitly partial pilot, never a full-corpus claim. Normalize locally from
the pinned source and verified metadata before independent consumer QA.
No compiled project or source text is uploaded by this workflow.

For licensed corpora requiring very expensive builds of individual roots,
the completed-build checkpoint route above remains applicable. Do not
substitute public build caches for permission to redistribute. A metadata
shard is a different checkpoint boundary from a compiled build checkpoint.

## Source-referenced Git release packages

For authoritative Git exact-graph artifacts, the normal release packager
supports `--source-reference`. This opt-in format omits exactly
`artifact/sources.jsonl` from the distributed archive; the manifest, graph,
producer/consumer receipts, exact Git descriptor and all other members remain
bound to the existing artifact identity. The consumer retrieves the pinned
Git revision (no Lean build), enumerates the same tracked source scope, and
recreates the omitted member. Its bytes must match the canonical manifest
hash before extraction and normal full-artifact verification. All existing
release formats and coverage gates are unchanged. Cold recovery additionally
depends on availability of the pinned upstream Git commit; warm serving does
not fetch source or execute Lean. The v1 reader first tries the current scanner;
if the recorded member hash differs, it tries the scanner from before #502
(no explicit `public` modifier), then the version from before #347 (also no
inline attributes or declaration-boundary correction).
This compatibility policy is recovery-only: the exact immutable member hash
must match, and newly built artifacts always use the current scanner.
Do not claim a successful recovery when the upstream is unavailable or no
reconstruction matches the recorded bytes. This route stores
the research graph without requiring an additional public copy of all source
text.

### Exact declaration identities (#37)

For the Mathlib order candidate, use the separately pinned
`producer/runners/leandepviz-exact-names.json` in the native-shard plan.
The adapted exporter writes the actual Lean Name for node fullName, exactly
as it already does for edge endpoints. Module ownership remains separate.
The legacy adapter and runner remain unchanged for existing accepted artifacts. The maintained pure adapter reuses the legacy trimming routine. The worker executes the historical pinned adapter and requires byte equality with the maintained variant before checking the pinned exporter digest.
Do not reuse old fingerprints for a rebuild with the new exporter.

Hosted comparison 46813271859 reproduced the legacy ambiguous not_iff error
and passed the unchanged guard with exact names. All 20,330 raw node rows
match after independently projecting the 3,765 renamed identities back to
legacy form; all 189,586 raw edge rows match. The exact in-scope graph contains
1,159 nodes and 7,406 edges. See [the comparison receipt](../research/exact-name-export/37-mathlib-parity.json)
and `scripts/check_exact_name_export.py`. The branch-scoped diagnostic
workflow is retained at d86562c, not enabled on every production run. This
qualification applies to the tested environment; other rebuilds still
require their own acceptance.

### Independent native checkpoint acceptance

For a completed native-shard plan, register the exact original run, archive
and member digests, expected normalized identity, and plan in
`producer/pilots/<source-id>-recovery.json`. The
`lean-native-checkpoint-consumer.yml` workflow verifies these pins, normalizes
the pinned source without rebuilding Lean, and transfers the artifact to a
separate source-free consumer job. The source descriptor, runner and plan
must match the successful producer revision byte for byte. Normalization uses a detached worktree at that exact
producer revision; current verification and replay must match the pinned
artifact identity, and a fresh current source-free consumer repeats both
reports byte for byte. Unrelated serving-code drift is not a reason to
recompile Lean. Historical producer code is used only in the read-only
normalization job, never in the current independent consumer. The independent
job emits the existing consumer receipt.

The release packager also recognizes this exact project workflow on main,
as approved in #320. It binds the consumer and workflow revision, recovery
descriptor and plan at that revision, raw graph and authority receipt hashes,
and normalized identity. The legacy producer acceptance paths remain unchanged.
Package acceptance does not imply catalog selection, live parity, or mathematical
proof certification. Durable storage retains the standing authorization above.

### Lentil lexical refresh packaging pilot (#349)

Before running the explicit `--lexical-refresh-baseline-archive` and
`--lexical-refresh-baseline-receipt` package route, fetch canonical `origin/main`.
The packager compares the local tracking ref with the canonical GitHub main
head and refuses stale or unreachable state. It validates the exact registered
qualification revision, main-pinned evidence, immutable baseline digests and
candidate bytes captured for the archive. Temporary snapshots are discarded
on exit. The pilot builds a full package only; this is not release publication
or catalog selection. Recheck the accepted catalog before any later promotion.

The same explicit lexical-only packaging route also accepts the independently
qualified Veil and CLRS-Lean generations from run 47510677157. A finite profile
registry selects the exact descriptor, runner, baseline asset digests,
qualification revision, candidate identity and qualification digest. Each
profile binds its own main-pinned evidence; the default producer/checkpoint
routes are unchanged. The full package includes source bytes even when the
baseline used the historical Git source-reference format. The packager itself
does not select the catalog or publish a release.

Delivery checkpoint (2026-12-05): all three exact lexical refreshes have since
been independently qualified, published and selected (#357/#361), and verified
through native MCP on the unchanged server revision. The registered packaging
profiles are deliberately finite; a future corpus or generation requires its
own reviewed evidence/profile. Do not retry a completed historical pilot on a
superseded baseline. Normal source/graph/authority changes remain on their
existing producer acceptance paths. See [#349](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/349)
for receipts and the [current generation contract](../research/stateless-serving/data-generations.md)
for selection and serving.
