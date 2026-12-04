---
id: behavior-evidence
name: Changed behavior test evidence
mode: warning
report: coderabbit
paths:
  - "src/**"
  - "gateway/**"
  - "producer/**"
  - "scripts/**"
  - "tools/**"
  - "qa/**"
  - "config/**"
  - "plugin-overlays/**"
  - ".github/workflows/**"
  - "research/stateless-serving/**"
  - "research/portable-journal/**"
---
Using the reviewed diff and repository-visible code and tests, identify material changes to source/artifact identity, evidence grades, partial or unavailable corpus semantics, recovery, resource bounds, or the search-only producer/consumer boundary. Inspect relevant existing or changed test assertions; existing tests may suffice. Keep live query and producer acceptance evidence separate from offline assertions.

- Passed: no material change in scope, or relevant assertions support each identified changed contract. Cite paths.
- Failed (Warning): identify a concrete missing or contradictory assertion for a changed contract, citing source and tests.
- Inconclusive: the contract or necessary evidence cannot be established. Explain what is missing without inferring a defect.

This is advisory review of visible assertions, not a proof audit, CI attestation, CRAP estimate, deployment decision or promotion gate. Do not rely on access to PR comments or private runtime evidence. Preserve existing canonical QA and separate acceptance workflows.
