# Design: evidence-selection

## Non-goals
No semantic rank, proof, Bayesian scoring or automatic selector.

## Affected areas
- `.specd/archive/.specd-index.jsonl`
- `.specd/metadata/default/helper/evidence-selection/metadata.json`
- `.specd/archive/20261130-020005-evidence-selection/design.md`
- `.specd/archive/20261130-020005-evidence-selection/manifest.json`
- `.specd/archive/20261130-020005-evidence-selection/proposal.md`
- `.specd/archive/20261130-020005-evidence-selection/tasks.md`
- `.specd/archive/20261130-020005-evidence-selection/specs/default/helper/evidence-selection/spec.md`
- `.specd/archive/20261130-020005-evidence-selection/specs/default/helper/evidence-selection/verify.md`
- `src/theseus_repo_search/helper_evidence_selection.py`
- `src/theseus_repo_search/cli.py`
- `src/theseus_repo_search/query_capabilities.py`
- `tests/test_helper_evidence_selection.py`
- `tests/test_agent_cli.py`
- `tests/test_query_capabilities.py`
- `tests/test_helper_specd_contract.py`
- `tools/specd/check-diff.py`
- `tools/specd/check-graph.py`
- `specs/helper/evidence-selection/spec.md`
- `specs/helper/evidence-selection/verify.md`

## Approach
Reuse the same verified rank and context query, then measure candidate subsets using the existing packet encoder. Cache only measured size and objective values, not whole responses. Exact small-set enumeration; greedy bounded incremental evaluation. Outer selection envelope includes explicit objective, algorithm, budget, metrics, omissions and status. Keep the original packet's retrieval status. No hidden strategy switch.

## Testing
Synthetic competing objectives, exact independent enumeration, boundary and omission checks, real CLI fixture, native SpecD and full QA, live controls.
