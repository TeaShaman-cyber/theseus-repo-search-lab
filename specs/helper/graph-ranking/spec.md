# Graph ranking

## Purpose
Help researchers choose existing dependency branches toward a known target without another model inference.

## Requirements

### Requirement: GR-01 Exact bounded input and provenance
The helper MUST require 1–32 distinct exact Lean candidate IDs and one exact target ID in an explicitly selected accepted corpus. It MUST use one existing bounded reverse-dependency traversal (depth 0–5, edge budget 1–500). Ranking MUST be bound to the returned current catalog, artifact, selected split and target identity. Mismatched or malformed evidence MUST be rejected; no implicit cross-corpus alignment or retry.

### Requirement: GR-02 Deterministic witnessed ranking
Only elaborated value-dependency edges MUST participate. For each candidate with a witnessed path, report distance and ordered edge witness toward the target, sorted by distance then exact ID. Cycles MUST terminate; equal distances do not establish different scientific merit. Candidates without evidence MUST be separately retained as unwitnessed.

### Requirement: GR-03 Honest uncertainty and existing interface
Incomplete exact traversal MUST be DEGRADED, with observed distances only upper bounds. Preview or static evidence MUST NOT yield elaborated paths or optimality claims. Even complete bounded traversal MUST NOT imply global absence, proof certification or semantic equivalence. The read-only CLI MUST expose the explicit bounds and provenance; no extra model or service.

## Spec Dependencies
- `default:helper/corpus-awareness` — accepted catalog and artifact identity.
