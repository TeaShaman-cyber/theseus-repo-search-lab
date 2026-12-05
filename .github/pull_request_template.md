## Search-user outcome

<!-- State the real user query, coverage/reliability/latency failure, or
retrieval/navigation improvement. If none, explain why this PR belongs here. -->

## Scope gate

- [ ] This change serves fast retrieval/navigation of existing formal mathematics or its supporting infrastructure;
      it does **not** turn Repository Search into a theorem prover.
- [ ] Matching/provenance/evidence labels are not presented as a proof verdict.
- [ ] No new Lean axiom audit, `sorry` audit, mathematical certification,
      source build, or Mathlib run is made an implicit prerequisite for
      searching an already accepted release.
- [ ] If the change truly requires scientific proof/axiom verification, that
      separate scope and authorization are explicitly linked; it is not
      smuggled into corpus admission or search acceptance.

## Observable acceptance

<!-- State exact tests / search receipts, not just intended behavior. -->

- [ ] `./tools/dev/check` on the exact head (or explicitly NOT RUN for
      documentation-only changes).
- [ ] Phase-appropriate hosted checks/results are linked, or marked NOT RUN
      with reason.
- [ ] For retrieval-runtime changes: actual cold and warm query receipts,
      searched/unavailable corpus counts, and runtime-recovery status are
      linked or explicitly UNVERIFIED.
- [ ] For corpus admission: source identity, scope, provenance, independent
      consumer recovery and applicable live coverage are checked; evidence
      labels do not certify mathematical correctness.
- [ ] Changes to authorization, publication, or canonical data authority
      follow the applicable project contract; this checklist grants no authority.
- [ ] The exact branch head and relevant files are read back before merge.

Related boundaries: [#118](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/118)
(agent/process scope), [#117](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/117)
(historical multi-corpus recovery acceptance, closed), [#34](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/34)
(closed proof-evidence expansion).
