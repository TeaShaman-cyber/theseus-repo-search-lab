# Generated declaration source-range pilot (#364)

The compiler environment, not declaration-name similarity, supplies the source
relationship. `producer/lean/ReadDeclarationRanges.lean` is an isolated research
helper for an already loaded environment: verify exact kernel name and module
ownership before reading the direct registered range and selection range.
It deliberately bypasses the parent and builtin fallbacks of
`Lean.findDeclarationRanges?`. A known declaration without a range differs
from a missing or foreign declaration. The helper does not create declarations.

The fixture compiles a split module and imports its private environment using
`import all`. The witness asserts six direct ranges (structure, constructor,
field, parent projection, anonymous instance and ordinary definition), rejects
missing/foreign names, and distinguishes a recursor's absent direct range from
the inherited range returned by the general Lean API. The equation declaration
may be absent in an imported environment, even if used in a theorem during
compilation; no on-demand equation realization or name-based fallback is used.
An existing equation without a direct range is likewise not a source witness.

Local Lean 4.28.0: all seven range controls passed, equation unavailable.
The existing native lexical CI job also runs the imported fixture with pinned
Lean 4.34.1. This is producer research only; not a proof-grade change, a verified
link to any currently accepted corpus, or a source-binding schema migration.
Future work: bind compiler ranges to the exact pinned source bytes and artifact
identity, retain the distinction between direct and inherited source relations,
then replay the actual Veil, CLRS and Mathlib witnesses. Keep unverified links
missing. No Lean invocation in query-time consumers.
