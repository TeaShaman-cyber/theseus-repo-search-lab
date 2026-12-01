# Native structural discovery

## Purpose
Make bounded mathematical discovery a single explicit research operation without inventing evidence.

## Requirements

### Requirement: ND-01 Explicit bounded execution
The discover operation MUST use the existing graph-search payload at fixed limit 5, depth 2, graph-limit 30, forward direction and ungrouped mode. Mode and source filter are explicit options; context limit MUST be 1 or 2, default 2. Each distinct valid exact source/root pair is selected in existing hit order up to the limit. Each context uses depth 1, max-edges 30 and 1000 estimated source tokens. No retries, alternate modes, models or automatic ranking. No hits means no context calls.

### Requirement: ND-02 Preserve identity and bounded coverage
The full discovery payload MUST be preserved. Context evidence MUST match current catalog digest, accepted artifact, candidate, source revision and exact target. Wrong or missing binding MUST NOT be accepted. List omitted exact pairs and count hits without valid exact bindings. Preserve individual failure status and independent graph/lexical evidence; partial contexts, omitted roots or graph coverage failures MUST NOT upgrade completeness. UNKNOWN without hits is only bounded search evidence.

### Requirement: ND-03 Native route parity
The CLI MUST advertise discover through capabilities and startup. Successful constituent payloads MUST equal corresponding existing direct operations at identical parameters. Existing graph-search, context and advisory routing semantics MUST remain unchanged. No new query-time process or dependency. This is retrieval, not proof, semantic rank or global absence.

## Spec Dependencies
- `default:helper/corpus-awareness` — accepted catalog identity.
