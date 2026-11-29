# Proposal: evidence-routing

## Motivation
Reduce repeated model/tool work by making safe bounded follow-up choices from previously retrieved evidence.

## Current behaviour
The existing capability registry describes operations. The #263 pilot maps selected occurrences to snippets or graph requests. Corpus-awareness reconciles catalog snapshots separately.

## Proposed solution
Use the existing trusted typed search result and catalog reconciliation to recommend one explicit next action or abstain. Separate supported operation, evidence identity and actual execution. Keep existing query routes intact.

## Specs affected
### New specs
- `default:helper/evidence-routing`: bounded typed follow-up decisions.
  - Depends on: default:helper/corpus-awareness

### Modified specs
None.

## Impact
One isolated helper module, requirement-linked tests, scoped graph QA and native change archive. No production CLI change or external dependencies.

## Technical context
Issue #265; #263 grouped pilot; Needle #55 typed decision semantics. The internal decision is not a second canonical schema or a claim of Needle v1 serialization compatibility. The source result must come from the trusted retrieval layer, not an unvalidated model payload.

## Open questions
None blocking this narrow offline slice. Live dispatch, adapter to external typed-decision schema, free-form intent and learned ranking are not included.
