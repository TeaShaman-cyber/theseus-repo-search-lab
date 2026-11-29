# Corpus awareness

## Purpose
A helper must distinguish an unchanged selected corpus from a changed federation so that historical evidence is not silently rebound or unnecessarily discarded.

## Requirements

### Requirement: CA-01 Current catalog controls selection
The current validated accepted catalog MUST determine selectable source IDs. Added accepted entries MUST be discoverable without helper source changes. Removed and unknown entries MUST NOT be selectable.

### Requirement: CA-02 Selected evidence identity is reconciled
Reuse MUST require a selected entry in both validated catalog snapshots, the same release repository and exact equal accepted entry (including artifact, fingerprint and projection pins). A changed or removed entry MUST block reuse. An unrelated catalog change MUST NOT block unchanged selected-entry evidence. This comparison concerns immutable evidence identity, not live availability or validation of arbitrary supplied evidence.

### Requirement: CA-03 Federation freshness is separate
The helper MUST report both canonical catalog digests and whether they match. Different digests MUST mark old federation coverage stale even when selected-entry reuse is allowed. Matching digests MUST NOT imply live service health.

## Constraints
Pure offline comparison of validated catalog objects. No backend calls, catalog writes, implicit admission, evidence promotion or theorem proof. Existing runtime routes remain unchanged.

## Spec Dependencies
_none_
