# Design: evidence-routing

## Non-goals
No new backend, subprocess dispatch, CLI, model, external schema, cross-corpus alignment, automatic fallback or proof.

## Affected areas
- `.specd/archive/.specd-index.jsonl`
- `.specd/archive/20261129-155522-evidence-routing-reviewed/design.md`
- `.specd/archive/20261129-155522-evidence-routing-reviewed/manifest.json`
- `.specd/archive/20261129-155522-evidence-routing-reviewed/proposal.md`
- `.specd/archive/20261129-155522-evidence-routing-reviewed/specs/default/helper/evidence-routing/spec.md`
- `.specd/archive/20261129-155522-evidence-routing-reviewed/specs/default/helper/evidence-routing/verify.md`
- `.specd/archive/20261129-155522-evidence-routing-reviewed/tasks.md`
- `.specd/metadata/default/helper/evidence-routing/metadata.json`
- `specs/helper/evidence-routing/spec.md`
- `specs/helper/evidence-routing/verify.md`
- `src/theseus_repo_search/helper_routing.py`
- `tests/test_helper_routing.py`
- `tests/test_helper_specd_contract.py`
- `tools/specd/check-diff.py`
- `tools/specd/check-graph.py`

## Approach
Reuse MultiCorpusResult, MultiCorpusHit, SearchHit, accepted_catalog_sha256 and reconcile_corpus. Iterate groups when grouped, otherwise hits. Match exact candidate ID and source membership. Reuse text or return an argv tuple with explicit existing limits. Never execute it. Preserve prior/current digest, artifact identity and candidate in the receipt. Use Needle semantics, not a competing cross-project schema.

## Testing
TDD focused scenarios, negative identity and ambiguity controls, real typed fixture using the accepted catalog, native graph and context, canonical QA, CRAP and exact-head review. No model performance claim.
