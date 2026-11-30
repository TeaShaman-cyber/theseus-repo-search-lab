# Evidence selection

## Purpose
Choose a bounded subset of existing exact mathematical paths for a specified structural research objective.

## Requirements

### Requirement: ES-01 Explicit objective and bounded algorithm
The operation MUST require one objective (edges, paths, entrances) and one algorithm (exact or greedy). Exact MUST reject more than 12 requested candidates, greedy more than 32. No implicit fallback or universal relevance. Edges count distinct complete edge objects, paths count retained candidates, entrances count distinct final edge objects.

### Requirement: ES-02 Whole evidence and honest budget
Every successful response MUST fit its full canonical UTF-8 JSON byte ceiling. Preserve complete selected paths, identical source context, provenance, unwitnessed IDs and explicit omitted witnessed IDs. Preserve original retrieval statuses separately; partial selection MUST be DEGRADED even if retrieval is complete. If the empty selection cannot fit, block without truncation. Existing evidence-packet unchanged.

### Requirement: ES-03 Determinism and qualification
Exact MUST maximize the selected objective over all witnessed subsets, then minimize canonical response size, then use deterministic mask order. Greedy MUST choose positive marginal objective gain per added byte with deterministic ties and never claim optimality. Both only describe the bounded witnessed graph, not proof, semantic relevance or unseen paths. The CLI MUST advertise explicit bounds and method.

## Spec Dependencies
- `default:helper/evidence-packet` — reversible source and graph packet.
