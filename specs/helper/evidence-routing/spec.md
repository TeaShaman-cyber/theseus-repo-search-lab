# Evidence routing

## Purpose
Select the smallest justified follow-up action from a previously retrieved corpus occurrence while preserving evidence identity, scope and uncertainty.

## Requirements

### Requirement: ER-01 Selected evidence is bound to its accepted snapshot
The helper MUST accept a trusted MultiCorpusResult and explicitly selected candidate ID. It MUST require the result catalog digest to equal the previous validated catalog digest and exactly one selected occurrence. Duplicate or missing selection MUST NOT produce a route. The previous selected entry MUST reconcile with the current catalog before evidence reuse or graph probing. Federation freshness MUST remain separate from local eligibility.

### Requirement: ER-02 Bounded typed decisions preserve intent
For snippet intent, existing nonempty source text MUST be reused without another retrieval operation. For dependencies or path-and-target-source intent, the helper MUST require an exact graph declaration ID, never a lexical hint. A path target MUST be explicitly supplied as an exact declaration ID in the selected corpus. A probe MUST propose only an existing bounded query operation (deps or path-context) on that source. It MUST NOT claim that a target exists or that a query has succeeded. Missing sufficient binding MUST yield UNKNOWN, malformed inputs ERROR, out-of-scope intent NO_CALL. No automatic alternative intent or cross-corpus graph edges.

### Requirement: ER-03 Decision is not execution
Every decision MUST expose a reason, preserve selected candidate/source identity when known, and report backend availability as NOT_CHECKED. PROBE MUST NOT imply backend health or verification. READY is restricted to the supplied immutable lexical evidence, not current global search completeness. The helper MUST NOT execute a query, call a model, assign synthetic confidence, grant authority or retry.

## Constraints
Internal typed input from trusted retrieval; no arbitrary external payload admission. No new backend dependency, proof certification, automatic fallback or CLI change.

## Spec Dependencies
- `default:helper/corpus-awareness` — validated selected-entry reconciliation and federation currentness.
