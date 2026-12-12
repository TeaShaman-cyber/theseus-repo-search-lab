# Verification: discovery-cli

## Requirements

### Requirement: ND-01 Explicit bounded execution

#### Scenario: Finite budget and order

- **GIVEN** zero, lexical-only, duplicate and multiple exact hits
- **WHEN** executing discovery with a valid budget
- **THEN** call context for at most two distinct exact pairs in rank order
- **AND** reject invalid budget before providers run

#### Scenario: Partial matches and eligible enrichment

- **GIVEN** weak bound hits, unbound hits, exact hits and full literal matches
- **WHEN** executing automatic discovery
- **THEN** use grouped coverage, preserve lexical evidence and skip only partial-match enrichment with explicit reasons
- **AND** do not acquire a graph client when no eligible bound seeds remain
- **AND** a strong occurrence of a root is not suppressed by a weaker occurrence

### Requirement: ND-02 Preserve identity and bounded coverage

#### Scenario: Independent partial and failure observations

- **GIVEN** degraded retrieval, context errors or stale and mismatched identity
- **WHEN** composing the response
- **THEN** preserve initial evidence, report omissions and refuse wrong identity
- **AND** never upgrade incomplete evidence

### Requirement: ND-03 Native route parity

#### Scenario: Evidence mode and explicit route parity

- **GIVEN** the same catalog and provider fixture
- **WHEN** running evidence-mode discover and corresponding direct graph-search and context
- **THEN** constituent payloads are equal and capabilities advertise the operation
- **AND** explicit graph-search is not restricted by the automatic discovery policy
