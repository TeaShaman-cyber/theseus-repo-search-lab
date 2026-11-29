# Design: corpus-awareness

## Non-goals
No new backend, network probe, corpus admission, CLI command, automatic retry, or whole-repository migration.

## Affected areas
- `src/theseus_repo_search/helper_corpus.py` — pure selected-entry reconciliation and current source listing.
- `tests/test_helper_corpus.py` — requirement-linked deterministic scenarios.
- `tools/specd/check-changes.py` — development-only QA.
- `tools/specd/check-diff.py` — development-only QA.
- `tools/specd/check-graph.py` — development-only QA.
- `tools/specd/install` — development-only QA.
- `tools/specd/package.json` — development-only QA.
- `tools/specd/package-lock.json` — development-only QA.
- `tools/dev/specd-check` — development-only QA.
- `tests/test_dev_check.py` — development-only QA.
- `tests/test_helper_specd_contract.py` — development-only QA.
- `specd.yaml` — development-only QA.
- `AGENTS.md` — development-only QA.
- `README.md` — development-only QA.
- `.gitignore` — development-only QA.
- `tests/test_helper_specd_diff.py` — development-only QA.
- `tools/dev/check` — existing QA integration.
- `.github/workflows/workflow-lint.yml` — exact committed PR head and base validation.

## Approach
Reuse AcceptedCatalog and accepted_catalog_sha256. Compare frozen AcceptedCorpus values and release repository, not just source names. Return a frozen receipt of separate reuse and federation decisions and NOT_CHECKED availability. No currentness claims beyond input snapshots. Protect only the helper file initially with native archive coverage. Existing query runtime does not import SpecD.

## Testing
Synthetic validated fixtures, including addition, removal, replacement of each identity pin, changed repository, and reorder. Existing local QA and exact-head hosted CI. Native structural validation and lifecycle, scoped diff coverage, negative archive control, graph symbol resolution. No claim of semantic correctness from graph links alone.

This replacement archive records review corrections to the unmerged initial proposal; it does not assert earlier review approval.
