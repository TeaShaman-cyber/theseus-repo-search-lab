# Verification: Evidence routing

## Requirements

### Requirement: ER-01 Selected evidence is bound to its accepted snapshot
#### Scenario: Catalog and candidate binding
- **GIVEN** trusted results with a wrong catalog digest, missing or ambiguous selected candidate
- **WHEN** a follow-up is requested
- **THEN** the result is ERROR without a probe

#### Scenario: Catalog addition or replacement
- **GIVEN** an unchanged selected entry with unrelated catalog addition, or a replaced selected entry
- **WHEN** routing runs
- **THEN** unrelated addition permits local reuse with stale federation and replacement yields UNKNOWN without a probe

### Requirement: ER-02 Bounded typed decisions preserve intent
#### Scenario: Reuse and exact graph probe
- **GIVEN** selected nonempty text or an exact graph binding
- **WHEN** the corresponding snippet, dependency or path intent is requested
- **THEN** existing text is READY or a bounded matching operation is proposed as PROBE
- **AND** no lexical hint is converted into a graph ID

#### Scenario: Insufficient or invalid input
- **GIVEN** missing text, lexical-only binding, missing path target, malformed explicit target, or unsupported intent
- **WHEN** routing runs
- **THEN** missing evidence is UNKNOWN, malformed target is ERROR, and unsupported intent is NO_CALL
- **AND** no alternative probe is emitted

### Requirement: ER-03 Decision is not execution
#### Scenario: Advisory result
- **GIVEN** a valid explicit graph follow-up
- **WHEN** routing runs
- **THEN** the decision exposes reason and selected provenance with availability NOT_CHECKED
- **AND** only a bounded proposal is returned
