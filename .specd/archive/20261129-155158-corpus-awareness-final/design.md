# Design: corpus-awareness

## Non-goals
No new backend, network probe, corpus admission, CLI command, automatic retry, or whole-repository migration.

## Affected areas
- `.github/workflows/workflow-lint.yml`
- `.gitignore`
- `.specd/archive/.specd-index.jsonl`
- `.specd/archive/20261129-155158-corpus-awareness-final/design.md`
- `.specd/archive/20261129-155158-corpus-awareness-final/manifest.json`
- `.specd/archive/20261129-155158-corpus-awareness-final/proposal.md`
- `.specd/archive/20261129-155158-corpus-awareness-final/specs/default/helper/corpus-awareness/spec.md`
- `.specd/archive/20261129-155158-corpus-awareness-final/specs/default/helper/corpus-awareness/verify.md`
- `.specd/archive/20261129-155158-corpus-awareness-final/tasks.md`
- `.specd/metadata/default/helper/corpus-awareness/metadata.json`
- `AGENTS.md`
- `README.md`
- `specd.yaml`
- `specs/helper/corpus-awareness/spec.md`
- `specs/helper/corpus-awareness/verify.md`
- `src/theseus_repo_search/helper_corpus.py`
- `tests/test_dev_check.py`
- `tests/test_helper_corpus.py`
- `tests/test_helper_specd_contract.py`
- `tests/test_helper_specd_diff.py`
- `tools/dev/check`
- `tools/dev/specd-check`
- `tools/specd/check-changes.py`
- `tools/specd/check-diff.py`
- `tools/specd/check-graph.py`
- `tools/specd/install`
- `tools/specd/package-lock.json`
- `tools/specd/package.json`

## Approach
Reuse AcceptedCatalog and accepted_catalog_sha256. Compare frozen AcceptedCorpus values and release repository, not just source names. Return a frozen receipt of separate reuse and federation decisions and NOT_CHECKED availability. No currentness claims beyond input snapshots. Protect only the helper file initially with native archive coverage. Existing query runtime does not import SpecD.

## Testing
Synthetic validated fixtures, including addition, removal, replacement of each identity pin, changed repository, and reorder. Existing local QA and exact-head hosted CI. Native structural validation and lifecycle, scoped diff coverage, negative archive control, graph symbol resolution. No claim of semantic correctness from graph links alone.

This replacement archive records review corrections to the unmerged initial proposal; it does not assert earlier review approval.
