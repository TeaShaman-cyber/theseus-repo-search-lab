# Generated declaration source-range pilot (#364)

The compiler environment, not declaration-name similarity, supplies the source
relationship. `producer/lean/ReadDeclarationRanges.lean` is an isolated research
helper for an already loaded environment: verify exact kernel name and module
ownership before reading the direct registered range and selection range.
It uses `Lean.findDeclarationRangesCore?`, deliberately bypassing the parent
and builtin fallbacks of `Lean.findDeclarationRanges?`. A known declaration without a range differs
from a missing or foreign declaration. The helper does not create declarations.

The fixture compiles a split module and imports its private environment using
`import all`. The witness asserts six direct ranges (structure, constructor,
field, parent projection, anonymous instance and ordinary definition), rejects
missing/foreign names, and distinguishes a recursor's absent direct range from
the inherited range returned by the general Lean API.

The equation witness examines existing kernel constants, not name resolution.
A non-exposed public definition has a private equation name, an `@[expose]`
definition has a public equation name, and a private definition has a private
parent and equation name. In all three fixture cases, `declFromEqLikeName`
returns the expected candidate and the existing theorem type has that exact
parent as the head of its equality LHS. No direct equation range is registered;
parent ranges exist. This is a fixture observation, not a universal equation
classifier. Never realize a theorem to manufacture retrieval evidence. The
public spelling of a private equation must remain rejected. In Lean 4.28,
`mkEqLikeNameFor` on an imported definition may construct an equation name with
the importing module's private prefix (even for the exposed fixture); do not
use it to reconstruct an imported equation's identity. Compare the full
available kernel-name set before/after extraction; this detects additions and
removals, not all possible metadata mutations.

Local Lean 4.28.0: seven range controls and three equation controls passed,
kernel-name set unchanged. The existing native lexical CI job also runs the
imported fixture with pinned Lean 4.34.1. This is producer research only; not a proof-grade change, a verified
link to any currently accepted corpus, or a source-binding schema migration.
Future work: bind compiler ranges to the exact pinned source bytes and artifact
identity, retain the distinction between direct and inherited source relations,
then replay the actual Veil, CLRS and Mathlib witnesses. Keep unverified links
missing. No Lean invocation in query-time consumers.

## Local consumer pilot (2026-12-06)

The three exact accepted artifacts were replayed read-only. The opt-in
`context --source-links FILE --source-links-sha256 SHA256` path supplements
only missing ordinary bindings. It verifies the supplied digest, the Git
artifact identity and revision in the trusted projection, exact node ID and
module, the existing source row and its actual text hash, and line containment.
The public CLRS equation additionally checks its parent ID and the parent's
ordinary source row. It returns distinct `compiler_registered_range` and
`equation_parent_range` metadata. The latter's span and selection refer to
the parent, not the generated declaration. Neither is a proof certificate.
No query-time Lean, graph change, new source text, or mutation of a projection
is required. Unlisted missing declarations stay missing. For a declaration
with an ordinary binding, that binding wins; a sidecar link only fills a
missing binding. Recovered and ordinary chunks then share the existing
deterministic context ordering and prefix token budget (distance, path, line,
declaration ID). Consequently, an opt-in recovered chunk that sorts earlier
can displace a later ordinary chunk when the budget is tight; the omission is
reported as `TOKEN_BUDGET` and the result is `DEGRADED`. This is an explicit
tradeoff of the opt-in recovery path, not a default behavior. The three real
pilot replays at the default 4000-token budget retained all prior chunks.

Integrity failure is query-wide and fail-closed. If a sidecar link used by the
query fails a retrieval-time check (for example, an equation parent resolves
to a different source row), the whole context call returns
`BLOCKED_SOURCE_LINK_INTEGRITY`; it does not return a partial ordinary result.
The caller must retry without both sidecar options to obtain ordinary-only
context. Silently dropping a bad link would conceal a violated provenance
contract. This pilot is not automatically enabled for the hosted MCP.

The sidecars in `producer/pilots/generated-source-links/` were derived from
the independently checked compiler run receipts in its `evidence/` directory.
The receipts preserve the source-file hash and original native run references.
A caller must independently trust the selected sidecar digest and the compiler
evidence; a digest alone cannot authenticate a compiler run, or a forged
projection. `source_file_sha256` is preserved as informational provenance from
the native receipt and is checked against that receipt in the pilot fixture;
the query consumer does not reopen or re-hash the entire source file. Runtime
verifies the exact stored chunk bytes using `chunk_sha256`, not the original
entire source file or compiler output. Native column coordinates are retained,
not interpreted as byte offsets. The equation relation currently covers the
exact reviewed public `eq_def` shape only, not arbitrary generated/private
equation names.

| Corpus | Reviewed sidecar SHA-256 | Native evidence |
| --- | --- | --- |
| mathlib-order | `4e024fe4a6e8b63116afa69d04ac5a9c23a81396b986e0ce38aa4cca1222d5fc` | issue #364, comment 7455892764 |
| veil | `893d13dd204329827b4a664efab3052c50790feb2760052a478ca762bff48319` | issue #364, comment 7456259173 |
| clrs-lean | `f407ad494a3fd4e86761ed0b7a29bcaa635bd968f865009fc4bfd939302db3c2` | issue #364, comment 7456298730 |

Actual local controls: OrderHom.lfp, Veil.LivenessMC.enabledOfOutcomes and
CLRS.Chapter02.mergeSortWork_zero: missing links 5/1/3 -> 0/0/0; graph edges
10/3/7 preserved exactly; all previous chunks retained. 4000-token budget
results FOUND (estimated 1221/461/817 tokens respectively). All three database
byte digests unchanged. This is local replay evidence, not live MCP acceptance.

## Reviewed hosted activation candidate

The Layerbase-backed Preview runtime selects reviewed supplemental links only
for an exact (source ID, accepted artifact identity, split projection SHA-256)
triple. It loads bytes from the packaged src/theseus_repo_search/reviewed-links directory with
an independently fixed SHA-256 pin. The packaged JSON files are exact
copies of the producer pilot sidecars; tests enforce byte parity. They are
included in the existing revision-bound runtime inventory. Unreviewed or
changed catalog identities use ordinary context, without reading a stale
sidecar. Matching but invalid sidecars fail closed. No client-supplied path,
digest, or link object enters the public MCP schema. The same context method
is used by discovery; structural ranking and packet operations are unchanged.

The actual-provider operator replay on merged #391 recovered 9/9 links and
preserved all 20 edges. With the hosted 1000-token cap, Mathlib has two
TOKEN_BUDGET omissions (956 selected estimated tokens); Veil and CLRS return
FOUND. With 4000 tokens all three return FOUND. Neither cap nor ordering
changes here. Production/alias activation requires separately verified
protected staging and exact deployment readback.

The configured sidecar reader is lazy: ordinary source lookup runs first
and passes the complete set of unresolved declaration IDs to a code-pinned
index. The optional sidecar is read only if at least one miss is in that
generation's reviewed declaration set. Unlisted misses never open the file,
so a corrupt sidecar cannot block context that has no eligible reviewed link.
Contexts fully served by ordinary source rows also never touch the sidecar. A
missing or unreadable optional sidecar then falls back to ordinary context and
logs a path-free warning. The existing context result remains authoritative:
unresolved generated declarations appear in missing_source and produce
DEGRADED; no source-link evidence is fabricated. A readable sidecar with a
wrong digest, invalid format, or inconsistent provenance remains fail-closed
when an eligible supplemental link is needed. Tests require the code-pinned
declaration index to match the sidecar's complete node-ID set. An explicit
trusted SourceLinks value takes precedence over the configured lazy reader.

Recovered chunks enter the existing deterministic ordering and shared context
token budget. They can displace later ordinary chunks in a bounded context;
the omitted_chunks list records each TOKEN_BUDGET omission. This is an explicit
shared-budget tradeoff, not an ordinary-only retry or a budget increase. In
the actual 1000-token Mathlib replay, both omissions were reviewed supplemental
links; all ordinary chunks from the no-sidecar baseline remained selected.

## Matrix Exponent constructor follow-up

Independent compiler run 47848777136 identifies the exact `Wire.bit` constructor,
its `Wire` inductive parent and a direct range at line 15, columns 2–7.
The immutable accepted source chunk `Network.lean:13:17` contains the exact
pinned source bytes. The reviewed sidecar uses `compiler_registered_range`,
not an equation-parent fallback. Actual read-only Turso/local graph replay
of `Tagged.cancel` at depth 1 / 4000 tokens: DEGRADED → FOUND, missing-source
1 → 0, all 24 graph edges and previous chunks preserved, graph bytes unchanged.
The hosted runtime pin is a candidate; deployment and its 1000-token context
budget require independent live verification. No corpus rebuild or authority change.

## Shared accepted-context reader

The governed CLI `query context` and the existing Layerbase-backed MCP context
route use one exact-generation reviewed reader in the core package. The reader
opens a sidecar only when the ordinary retrieval has a matching missing node.
The packaged assets and original producer pilots remain byte-identical.
No automatic activation is added to arbitrary local database contexts or to
other graph operations. This is a consumer integration change; hosted
activation still requires a separate deployment and readback.
