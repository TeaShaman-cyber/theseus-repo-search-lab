# Design: evidence-packet

## Non-goals
No model, storage, proof verification, semantic compression or new search route.

## Affected areas
- `.specd/archive/.specd-index.jsonl`
- `.specd/metadata/default/helper/evidence-packet/metadata.json`
- `.specd/archive/20261129-231720-evidence-packet/design.md`
- `.specd/archive/20261129-231720-evidence-packet/manifest.json`
- `.specd/archive/20261129-231720-evidence-packet/proposal.md`
- `.specd/archive/20261129-231720-evidence-packet/tasks.md`
- `.specd/archive/20261129-231720-evidence-packet/specs/default/helper/evidence-packet/spec.md`
- `.specd/archive/20261129-231720-evidence-packet/specs/default/helper/evidence-packet/verify.md`
- `src/theseus_repo_search/helper_evidence_packet.py`
- `src/theseus_repo_search/cli.py`
- `src/theseus_repo_search/query_capabilities.py`
- `tests/test_helper_evidence_packet.py`
- `tests/test_agent_cli.py`
- `tests/test_query_capabilities.py`
- `tests/test_helper_specd_contract.py`
- `tools/specd/check-diff.py`
- `tools/specd/check-graph.py`
- `specs/helper/evidence-packet/spec.md`
- `specs/helper/evidence-packet/verify.md`

## Approach
Keep common exact provenance in shared object, rank/context residuals intact; replace ordered rank paths with integer indices into exact canonical edge table. Expansion validates references and canonical form. Bound canonical compact JSON bytes, preserve source token estimate separately. CLI uses existing verified connection and two existing query operations. No silent partial selection.

## Testing
Requirement-linked RED/GREEN tests, exact independent CLI parity, native SpecD and canonical QA, live warm Poincare/CLRS and cold/warm small corpus.
