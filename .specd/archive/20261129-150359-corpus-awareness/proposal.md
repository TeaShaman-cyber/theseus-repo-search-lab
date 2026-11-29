# Proposal: corpus-awareness

## Motivation
Adding an unrelated corpus currently invalidates the research helper prototype's entire prior response. Preserve valid local evidence without pretending old federation coverage is current.

## Current behaviour
The accepted catalog already drives corpus selection and provides immutable artifact and split projection pins. The prototype in #263 rejects every catalog hash change. No durable helper reconciliation exists.

## Proposed solution
Introduce a pure read-only reconciliation of a previously accepted catalog and the current validated catalog, with separate selected-entry and federation currentness. Use native SpecD lifecycle and scoped deterministic QA for this helper, not a repository-wide rewrite.

## Specs affected
### New specs
- `default:helper/corpus-awareness`: catalog and selected-entry currentness.
  - Depends on: none

### Modified specs
None.

## Impact
One isolated Python module and its tests; development-only SpecD tooling and scoped QA. No changes to existing search operations, intake, storage or permissions.

## Technical context
#265 maintainer approved incremental SpecD adoption. #263 demonstrated conservative stale-catalog rejection. Existing accepted-catalog parser and hash are authoritative for this comparison. Local immutable evidence is not live backend health.

## Open questions
None blocking this bounded first slice. Route execution, graph analysis and external interfaces are later work.
