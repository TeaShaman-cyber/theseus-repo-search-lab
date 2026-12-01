# Verification: discovery-cli

## Requirements

### Requirement: ND-01 Explicit bounded execution
#### Scenario: Finite budget and order
- **GIVEN** zero, lexical-only, duplicate and multiple exact hits
- **WHEN** executing discovery with a valid budget
- **THEN** call context for at most two distinct exact pairs in rank order
- **AND** reject invalid budget before providers run

### Requirement: ND-02 Preserve identity and bounded coverage
#### Scenario: Independent partial and failure observations
- **GIVEN** degraded retrieval, context errors or stale and mismatched identity
- **WHEN** composing the response
- **THEN** preserve initial evidence, report omissions and refuse wrong identity
- **AND** never upgrade incomplete evidence

### Requirement: ND-03 Native route parity
#### Scenario: Existing CLI fixture
- **GIVEN** the same catalog and provider fixture
- **WHEN** running discover and direct graph-search and context
- **THEN** constituent payloads are equal and capabilities advertise the operation
