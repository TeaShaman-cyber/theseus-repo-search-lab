# Proposal: evidence-packet

## Motivation
#265 and Dreaming Worker #97 show repeated source and graph metadata can be factored without semantic summarization.

## Current behaviour
Rank-branches and context are independent results with redundant metadata and paths.

## Proposed solution
One read-only operation combines existing exact branch ranking and depth-zero target context. Store shared provenance once, and repeated exact edge objects once with packet-local indices. Preserve every original field and independent status, reject mismatched identity and oversized packets.

## Specs affected
### New specs
- `default:helper/evidence-packet`: bounded reversible assembly.
  - Depends on: default:helper/graph-ranking

### Modified specs
None.

## Impact
One pure helper and existing CLI routing. No backend, model, or acceptance changes.

## Technical context
Use canonical UTF-8 JSON bytes as explicit packet budget, not model tokens. Existing source token estimate remains.

## Open questions
Model comprehension and fixed-token comparison remain separate research.
