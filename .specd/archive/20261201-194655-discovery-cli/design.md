# Design: discovery-cli

## Non-goals
No proof, new provider, subprocess orchestration, semantic scoring or changes to advisory ER-03.

## Affected areas
- `src/theseus_repo_search/helper_discovery.py`
- `src/theseus_repo_search/cli.py`
- `src/theseus_repo_search/query_capabilities.py`
- `tests/test_helper_discovery.py`
- `tests/test_agent_cli.py`
- `tests/test_query_capabilities.py`
- `tests/test_helper_specd_contract.py`
- `tools/specd/check-diff.py`
- `tools/specd/check-graph.py`
- `specs/helper/discovery/spec.md`
- `specs/helper/discovery/verify.md`
- `README.md`
- `AGENTS.md`
- `tests/test_query_startup.py`
- `research/discovery-orchestration/verify_trace.py`
- `research/discovery-orchestration/README.md`

## Approach
Extract existing graph-search and context payload-producing paths without changing direct calls. Compose via a bounded helper over the validated catalog and internally generated evidence; map context query errors to the existing structured error envelope. Preserve input and omissions, validate each accepted source/root, use one catalog snapshot. Fixed research bounds from #287; no unconditional rank selection.

## Testing
Finite outcome reference model, exact identity and malformed binding checks, actual CLI fixture with direct payload parity, no-signal and failure controls, full QA and bounded live controls.
