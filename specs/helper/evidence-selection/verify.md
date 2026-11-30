# Verification: evidence-selection

## Requirements

### Requirement: ES-01 Explicit objective and bounded algorithm
#### Scenario: Explicit method
- **GIVEN** invalid methods or candidate counts
- **WHEN** validation runs
- **THEN** reject without query or silent fallback

### Requirement: ES-02 Whole evidence and honest budget
#### Scenario: Partial bounded selection
- **GIVEN** a packet with whole paths and a source context
- **WHEN** only some paths fit
- **THEN** preserve exact selected paths, omissions, source and original retrieval status
- **AND** block when empty envelope exceeds the limit

### Requirement: ES-03 Determinism and qualification
#### Scenario: Independent objective oracle
- **GIVEN** a small graph with competing objectives
- **WHEN** selecting exactly and greedily
- **THEN** exact agrees with enumeration for the selected objective and greedy stays bounded without optimality claims
#### Scenario: Existing read-only CLI
- **GIVEN** a real query fixture
- **WHEN** selecting with explicit objective and algorithm
- **THEN** return the declared packet without changing existing evidence-packet
