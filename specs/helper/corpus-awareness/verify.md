# Verification: Corpus awareness

## Requirements

### Requirement: CA-01 Current catalog controls selection
#### Scenario: New and removed entries
- **GIVEN** two validated synthetic catalogs with one added and one removed entry
- **WHEN** the helper lists current selectable sources
- **THEN** the added source is listed and the removed source is not

### Requirement: CA-02 Selected evidence identity is reconciled
#### Scenario: Unrelated addition
- **GIVEN** an unchanged selected entry and an added unrelated entry
- **WHEN** the helper compares the snapshots
- **THEN** selected-entry reuse is allowed and federation coverage is stale

#### Scenario: Selected entry replaced or removed
- **GIVEN** a selected entry with changed identity or missing in either snapshot
- **WHEN** reconciliation runs
- **THEN** reuse is blocked

#### Scenario: Repository authority changed
- **GIVEN** otherwise equal entries under different release repositories
- **WHEN** reconciliation runs
- **THEN** reuse is blocked

### Requirement: CA-03 Federation freshness is separate
#### Scenario: Canonical catalog comparison
- **GIVEN** identical accepted entries in different order
- **WHEN** reconciliation runs
- **THEN** canonical catalog hashes match and coverage is not stale
- **AND** availability remains NOT_CHECKED
