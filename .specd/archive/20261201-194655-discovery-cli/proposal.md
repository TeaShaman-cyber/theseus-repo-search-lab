# Proposal: discovery-cli

## Motivation
#265 and merged #287 show bounded retrieval parity on real mathematical tasks, without semantic relevance guarantees.

## Current behaviour
Agents must manually combine graph-search and exact context operations. The experimental subprocess wrapper is not a supported query surface.

## Proposed solution
Provide explicit read-only query discover, composing the existing payload paths in process.

## Specs affected
### New specs
- `default:helper/discovery`: bounded native discovery.
  - Depends on: default:helper/corpus-awareness

### Modified specs
None.

## Impact
Existing read-only backends, no new infrastructure, Lean, storage or credentials.

## Technical context
One graph search then at most two distinct exact contexts. Preserve individual evidence and omissions.

## Open questions
Semantic relevance and independent agent task success remain research questions.
