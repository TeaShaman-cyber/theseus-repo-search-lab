# Declaration evidence selection (research-only)

Owner #451; follows #34 without replacing the existing corpus-class,
release/replay eligibility, or detached axiom sidecar contracts. Search remains
search-only: statements and admitted declarations are still useful retrieval
evidence. No accepted-artifact identity or search-runtime change is required.

The first slice is a pure offline Python policy in
`theseus_repo_search.research_evidence`. A fixed population of declaration pins
(artifact SHA-256, source revision, exact declaration, proof-system identifier,
environment SHA-256) is evaluated using two separate inputs:

- Descriptive producer claims (completeness, provenance, reported check and
  optional reference). Missing information is unknown.
- Observations supplied by an independently authenticated caller, including
  exact pin, observed check outcome, presence of proof, complete transitive
  global axiom list or unknown, and external receipt SHA-256. Independent
  reproduction and informal-statement fidelity are recorded separately.

**Trust boundary:** the function does not authenticate execution, validate a
receipt signature, rebuild Lean or read a self-attesting JSON file. Constructing
an observation or supplying its digest is not a verification operation.
A producer-specific attestation resolver must be implemented and qualified
before connecting this policy to real research selection. Existing
`proof_evidence_sidecar` and `lean_axioms_output` supply reusable pinned
transcript validation but do not alone attest execution. No new proof authority
is claimed. Non-Lean observation fixtures exercise the policy contract only,
not an implemented Metamath adapter.

Policy version `declaration-research-selection.v1` binds a proof system and
explicit baseline global axiom set; STRICT admits only observed complete proofs
relative to that baseline. CONDITIONAL also permits a separately named set of
extra axioms, reporting their distinct reason. Neither admits Lean sorryAx,
direct or transitive, even if named in an allowlist. Ordinary local hypotheses
do not count as global axioms. A missing proof, failed check, unknown audit scope,
pin mismatch or contradictory negative producer claim cannot silently become
an included declaration. Producer-reported checks are not observations.

The immutable result preserves the population order, policy, claims,
observations, per-declaration reason/disposition and INCLUDE/EXCLUDE/UNKNOWN
counts. Inclusion means suitability under the selected research profile, not
mathematical truth, independent reproduction or statement fidelity.
Existing historical artifact/class records stay unchanged. Legacy missing
observations remain UNKNOWN (explicit negative claims may be excluded).

## Bounded actual Lean fixture

`tests/fixtures/lean_axioms/ResearchSelection.lean` was run directly with
Lean 4.28.0 (commit 7e01a1bf5c70fc6167d49c345d3bf80596e9a79b), exit 0.
Source SHA-256 1d9f8e3e0422f6337d0cdc6dfd7ecd3d209aa430c1269609f078c6d68cfdee5c;
captured stdout SHA-256 704372fab6302e6058c907fdfb84e3a2485051af90cefbfc659e6b7497fce885.
The ordinary hypothesis theorem has no global axioms, both admitted and
transitively dependent theorems use sorryAx, and the conditional theorem
uses a distinct global axiom. Deterministic replay of the pinned stdout via the
existing parser selects one declaration strictly and two conditionally.
This fixture is not a new audit of any accepted corpus.

Next slice: qualify source-bound observation resolution from existing accepted
artifact and external execution evidence, then expose a bounded research
selection consumer. Normal lexical/context/graph discovery and corpus admission
remain unchanged. Do not require exhaustive axiom audits for ingestion.
