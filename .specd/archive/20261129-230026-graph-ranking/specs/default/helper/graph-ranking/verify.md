# Verification: Graph ranking

## Requirements

### Requirement: GR-01 Exact bounded input and provenance
#### Scenario: Invalid or stale input
- **GIVEN** duplicate or malformed exact IDs, invalid bounds, or mismatched catalog, artifact, split or target evidence
- **WHEN** ranking is requested
- **THEN** reject the request without producing a ranking

### Requirement: GR-02 Deterministic witnessed ranking
#### Scenario: Mixed edge types and cycles
- **GIVEN** two candidates with value paths, a type-only shortcut, a cycle and an unwitnessed candidate
- **WHEN** ranking runs
- **THEN** retain shortest witnessed value paths, deterministic ties and the unwitnessed candidate separately

### Requirement: GR-03 Honest uncertainty and existing interface
#### Scenario: Partial and preview evidence
- **GIVEN** a bounded incomplete traversal or a preview graph
- **WHEN** ranking runs
- **THEN** mark incomplete evidence DEGRADED and do not claim exact optimum
- **AND** do not promote preview edges
#### Scenario: Actual read-only operation
- **GIVEN** the existing graph query fixture
- **WHEN** the rank-branches CLI is invoked
- **THEN** one reverse traversal supplies identity-bound ordered path evidence and explicit bounds
