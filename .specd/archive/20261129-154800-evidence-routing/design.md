# Design: evidence-routing

## Non-goals
No new backend, subprocess dispatch, CLI, model, external schema, cross-corpus alignment, automatic fallback or proof.

## Affected areas
- `src/theseus_repo_search/helper_routing.py` — offline typed decision and selected occurrence resolution.
- `tests/test_helper_routing.py` — ER-01 through ER-03 scenarios.
- `tools/specd/check-graph.py` — native resolution of new helper symbol and dependency context.
- `tests/test_helper_specd_contract.py` — declared verification witnesses.
- `tools/specd/check-diff.py` — explicit spec-to-file scope mapping.

## Approach
Reuse MultiCorpusResult, MultiCorpusHit, SearchHit, accepted_catalog_sha256 and reconcile_corpus. Iterate groups when grouped, otherwise hits. Match exact candidate ID and source membership. Reuse text or return an argv tuple with explicit existing limits. Never execute it. Preserve prior/current digest, artifact identity and candidate in the receipt. Use Needle semantics, not a competing cross-project schema.

## Testing
TDD focused scenarios, negative identity and ambiguity controls, real typed fixture using the accepted catalog, native graph and context, canonical QA, CRAP and exact-head review. No model performance claim.
