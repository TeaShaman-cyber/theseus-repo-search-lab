# Design: discovery-selection

## Non-goals
No semantic proof ranking, data migration, new provider, or hidden fallback.

## Affected areas
- `src/theseus_repo_search/helper_discovery.py`
- `src/theseus_repo_search/multicorpus.py`
- `src/theseus_repo_search/cli.py`
- `src/theseus_repo_search/query_capabilities.py`
- `research/stateless-serving/federation_tools.py`
- `tests/test_discovery_selection.py`
- `tests/test_agent_cli.py`
- `tests/test_helper_specd_contract.py`
- `README.md`

## Approach
Reuse existing literal FTS coverage and grouping before Top-K. Apply the full literal or exact bound seed rule only to automatic discovery. Preserve unbound and skipped diagnostics and the independent context identity checks. Explicit graph-search and evidence mode remain unchanged.

## Testing
RED/GREEN selection controls, duplicate root control, existing evidence-mode parity, full local QA and live hosted replay separately.
