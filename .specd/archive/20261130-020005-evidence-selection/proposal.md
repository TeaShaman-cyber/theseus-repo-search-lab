# Proposal: evidence-selection

## Motivation
#265 and #280 qualify distinct structural objectives. The maintainer wants a repertoire, not a universal utility score.

## Current behaviour
Evidence-packet either fits whole or blocks. Research scripts explore whole-path subsets but are not a runtime API.

## Proposed solution
Add an explicit select-evidence operation choosing objective and algorithm. Preserve all source context and provenance, candidate omissions and separate retrieval and selection boundaries.

## Specs affected
### New specs
- `default:helper/evidence-selection`: bounded selection.
  - Depends on: default:helper/evidence-packet

### Modified specs
None.

## Impact
Pure local computation plus existing read-only CLI route. No storage, models or provider changes.

## Technical context
Exact enumeration for up to 12 candidates, positive marginal gain per added byte for up to 32. Whole canonical response budget.

## Open questions
Semantic relevance, calibrated probabilities and actual model token budgets remain separate.
