# Design: corpus-awareness

## Non-goals
No new backend, network probe, corpus admission, CLI command, automatic retry, or whole-repository migration.

## Affected areas
- `src/theseus_repo_search/helper_corpus.py` — pure selected-entry reconciliation and current source listing.
- `tests/test_helper_corpus.py` — requirement-linked deterministic scenarios.
- `tools/specd/` — pinned development toolchain and scoped checks.
- `tools/dev/check` — existing QA integration.
- `.github/workflows/workflow-lint.yml` — exact committed PR head and base validation.

## Approach
Reuse AcceptedCatalog and accepted_catalog_sha256. Compare frozen AcceptedCorpus values and release repository, not just source names. Return a frozen receipt of separate reuse and federation decisions and NOT_CHECKED availability. No currentness claims beyond input snapshots. Protect only the helper file initially with native archive coverage. Existing query runtime does not import SpecD.

## Testing
Synthetic validated fixtures, including addition, removal, replacement of each identity pin, changed repository, and reorder. Existing local QA and exact-head hosted CI. Native structural validation and lifecycle, scoped diff coverage, negative archive control, graph symbol resolution. No claim of semantic correctness from graph links alone.
