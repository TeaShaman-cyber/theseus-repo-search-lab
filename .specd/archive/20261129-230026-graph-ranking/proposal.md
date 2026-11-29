# Proposal: graph-ranking

## Motivation
Agents repeatedly compare candidate branches even when exact dependencies already determine which candidates lead toward a known target.

## Current behaviour
The helper reconciles corpus identities and proposes individual follow-ups; #265 has only a diagnostic comparison of graph-first branch selection.

## Proposed solution
Rank explicit same-corpus candidates by witnessed value-dependency distance to an exact target from one bounded reverse-neighborhood query. Preserve unknown and partial results.

## Specs affected
### New specs
- `default:helper/graph-ranking`: deterministic graph-first candidate ranking.
  - Depends on: default:helper/corpus-awareness

### Modified specs
None.

## Impact
A pure helper, existing query dispatcher, bounded CLI interface, and tests. No provider, model, or catalog change.

## Technical context
#265 diagnostic; CLRS now accepted alongside 41 other corpora. Rank observed structural evidence, not mathematical truth or relevance. Refactor only touched code where useful.

## Open questions
No blocking questions for this slice; general semantic ranking and evidence assembly remain separate.
