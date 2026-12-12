# Native structural discovery

## Purpose

Make bounded mathematical discovery a single explicit research operation without inventing evidence.

## Requirements

### Requirement: ND-01 Explicit bounded execution

Discover MUST use fixed forward graph-search limit 5, depth 2 and graph-limit 30. Mode and source filter are explicit; context limit MUST be 1 or 2, default 2. Discovery mode MUST use existing literal coverage and exact-text grouping with occurrence provenance, and automatically enrich only graph-bound exact or full literal matches. Partial matches MUST remain lexical candidates, with skipped graph/context enrichment explicitly reported. Evidence mode retains the ungrouped direct all-term/exact route. Select distinct valid eligible exact source/root pairs in hit order up to the context limit. Context uses depth 1, max-edges 30 and 1000 estimated source tokens. No retries, alternate modes or models. No hits means no graph or context calls.

### Requirement: ND-02 Preserve identity and bounded coverage

The full discovery payload MUST be preserved. Context evidence MUST match current catalog digest, accepted artifact, candidate, source revision and exact target. Wrong or missing binding MUST NOT be accepted. List omitted exact pairs and count hits without valid exact bindings. Preserve individual failure status and independent graph/lexical evidence; partial contexts, omitted roots or graph coverage failures MUST NOT upgrade completeness. UNKNOWN without hits is only bounded search evidence.

### Requirement: ND-03 Native route parity

CLI MUST advertise discover through capabilities and startup. Evidence-mode discover MUST equal corresponding existing direct operations at identical parameters; automatic discovery applies only the ND-01 selection policy. Selected context evidence MUST retain direct context parity. Existing explicit graph-search, context and advisory routing semantics MUST remain unchanged. No new query-time process or dependency. This is retrieval, not proof, semantic rank or global absence.

## Spec Dependencies

- `default:helper/corpus-awareness` — accepted catalog identity.
