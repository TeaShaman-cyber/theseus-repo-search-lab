# Design: graph-ranking

## Non-goals
No general semantic relevance, learned policy, new graph backend, proof, or automatic dispatch of later research.

## Affected areas
- `.specd/archive/.specd-index.jsonl`
- `.specd/metadata/default/helper/graph-ranking/metadata.json`
- `.specd/archive/20261129-230026-graph-ranking/design.md`
- `.specd/archive/20261129-230026-graph-ranking/manifest.json`
- `.specd/archive/20261129-230026-graph-ranking/proposal.md`
- `.specd/archive/20261129-230026-graph-ranking/tasks.md`
- `.specd/archive/20261129-230026-graph-ranking/specs/default/helper/graph-ranking/spec.md`
- `.specd/archive/20261129-230026-graph-ranking/specs/default/helper/graph-ranking/verify.md`
- `src/theseus_repo_search/helper_graph_ranking.py`
- `src/theseus_repo_search/cli.py`
- `src/theseus_repo_search/query_capabilities.py`
- `tests/test_helper_graph_ranking.py`
- `tests/test_agent_cli.py`
- `tests/test_query_capabilities.py`
- `tests/test_helper_specd_contract.py`
- `tools/specd/check-diff.py`
- `tools/specd/check-graph.py`
- `specs/helper/graph-ranking/spec.md`
- `specs/helper/graph-ranking/verify.md`

## Approach
Reuse the existing rdeps operation and verified graph envelope. A reverse BFS over witnessed elaborated value edges builds one deterministic next-edge map, then reconstructs paths for explicit candidates. Use a separate small validator and path reconstruction helper. No changed traversal semantics. Complete means bounded indexed scope only. Expose partial distances without claiming a globally optimal branch.

## Testing
Requirement-linked unit tests, existing SQLite-backed CLI fixture, native SpecD gate, full QA, live CLRS and Poincare controls. Compare with individual direct queries only where semantics match.
