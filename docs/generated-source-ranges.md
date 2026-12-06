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
