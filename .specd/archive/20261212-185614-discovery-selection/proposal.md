# Proposal: discovery-selection

## Motivation
#465: live discovery spent graph/context reads on weak OR matches and hit hosted timeouts. Exact text grouping and literal coverage already exist.

## Current behaviour
Automatic discover uses corpus-local rank and ungrouped graph expansion, even for partial lexical overlap.

## Proposed solution
Use existing coverage and exact-text grouping for discovery-mode composition. Keep partial lexical hits and make skipped automatic graph/context enrichment explicit; retain exact and full literal enrichment.

## Specs affected
### New specs
None.
### Modified specs
- `default:helper/discovery`: candidate selection and explicit omissions; evidence-mode parity retained.
  - Depends on (added): none

## Impact
CLI and hosted discovery, existing read routes only.

## Technical context
Live broad evidence search found no all-term candidate; grouped discovery exposed a relevant lexical-only definition. Preserve original evidence grades, pins and bounds. Explicit graph-search and context remain available.

## Open questions
No implementation-blocking decision; general semantic relevance and full graph coverage remain outside this repair.
