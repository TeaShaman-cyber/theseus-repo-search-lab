# Accepted declaration coverage: observed-run evidence

GitHub Actions run 49368251055, attempt 1, exact PR510 head
a763b1f9f0c621c27fb0aa653781b5a88bb7f837, actual merge checkout
2433645dc5357f59c5fd0df1afa27a58262585af. Both jobs succeeded.
The exact provider ZIP bytes were independently downloaded and matched
the provider API digests:

- nikolaou.zip: artifact 16796878155, SHA256 4944f3a8df7c86ab51524376866ecc72cf4f04ffac576fc19594e4fb84d89519.
- marton.zip: artifact 16796084000, SHA256 4a38e9f24b6f41e00cf7b33bceb6cabeea3cfe48836f63cd42fc17cb20970e72.

The complete accepted theorem-node inventories (30 and 1 respectively)
were matched to the actual exact-name reports; accepted source revisions,
resolved lock hashes and execution status were checked. Replay receipts
record the environment observation digest (compact sorted JSON of member
SHA256 values), original stdout digest, and existing strict policy decisions.
All 30 Nikolaou declarations INCLUDE; Marton EXCLUDE due to sorryAx.
Without observations all 31 remain UNKNOWN. The new reviewed registry
uses these fixed source-bound ZIP digests, not arbitrary supplied receipts.
The earlier Gauss audit remains retained separately.

This is observed Lean axiom closure on these exact source and dependency
pins, not independent mathematical proof recreation or statement fidelity
review, nor a byte-identical attestation of every historical import binary.
No accepted catalog or corpus-level grade has been changed.

## Registering further reviewed batches

The checked-in registry.json is a versioned review surface, not a discovery
mechanism or an attestation supplied by a query caller. It replaces the former
Python constants; no Python edit is needed for additional conforming batches.
Retain existing original ZIPs and historical replay receipts.

1. Choose exact accepted artifact identity, fingerprint and authoritative
   source revision. Verify the accepted package and its theorem node inventory,
   then select a disjoint batch of at most 512 theorem names. Do not copy
   producer-reported proof grades as observed verification.
2. Run an isolated, reviewed Lean audit of those declarations with pinned
   runtime, source and resolved dependency lock. Require actual theorem
   constants, successful execution, exact axiom reports, and preserve the
   ten-member ZIP layout of this directory's existing witnesses.
3. Independently retrieve the provider artifact, compare its ZIP digest with
   provider metadata, verify actual run/head/attempt and accepted node pins.
   Compute the environment digest from the sorted compact JSON mapping
   of the seven environment member names to SHA-256 digests, as in the
   existing replay receipts. Preserve the raw ZIP and replay receipt.
4. Add a registry entry with the reviewed source/artifact/revision/fingerprint,
   environment, ZIP and stdout digests, lock digest, ZIP basename, exact names
   and run tuple [actual checkout commit, run id, attempt], all strings except
   the two arrays. A separate batch may have a different run/environment;
   duplicate declaration identities within the same source/artifact/revision
   are rejected, not silently replaced.
5. Review the data change and run the existing repository QA:
   PYTHONPATH=src:. python3 -B -m unittest discover -s tests -p test_reviewed_audit_registry.py
   and tools/dev/check. The all-batch regression verifies every registered
   ZIP and current accepted artifact/fingerprint. A successful local replay
   is not by itself proof of genuine runner execution; that authority remains
   the independently verified observation and reviewed Git change.

Runtime bounds: at most 256 batches in a 4 MiB registry, 512 declaration names
per batch, 64 KiB compressed witness and 2 MiB aggregate uncompressed member
sizes, 1 MiB per member and at most 32 candidates per query. Large audits need
disjoint batches; raising these bounds is a separate measured decision. Only
requested matching batches are read; malformed registry is DEGRADED, a bad
batch yields UNKNOWN for its candidates without suppressing valid disjoint
batches. No user-supplied path, registry, receipt or execution command is
accepted by select-proofs. The registry does not certify statement fidelity
or change graph/lexical results.
