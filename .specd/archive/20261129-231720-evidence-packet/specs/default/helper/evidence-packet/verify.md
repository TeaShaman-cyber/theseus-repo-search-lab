# Verification: Evidence packet

## Requirements

### Requirement: EP-01 Bound source and graph identity
#### Scenario: Mismatched evidence and partial results
- **GIVEN** a rank and source result with conflicting identity or a degraded source
- **WHEN** assembling
- **THEN** reject the mismatch and preserve degraded source metadata for matching inputs

### Requirement: EP-02 Reversible representation
#### Scenario: Shared edges and exact expansion
- **GIVEN** paths sharing an edge and distinct edges with different provenance
- **WHEN** packing and expanding
- **THEN** preserve canonical exact equality and reject invalid indices or unused entries

### Requirement: EP-03 Explicit budget
#### Scenario: Entire packet boundary
- **GIVEN** a complete packet and an exact UTF-8 byte limit
- **WHEN** the limit is sufficient or one byte too small
- **THEN** accept the former, block the latter, without truncation
#### Scenario: Read-only CLI
- **GIVEN** an existing test corpus
- **WHEN** invoking evidence-packet
- **THEN** reconstructed rank and source equal independent operations and the source budget remains explicit
