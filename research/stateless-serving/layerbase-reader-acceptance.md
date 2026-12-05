# Layerbase two-login acceptance test (#354)

This is a provider-facing test of a proposed database-scoped reader role over PGWire. It is not a request to test our production database, nor a claim that the proposed role is already available. All data are synthetic. The test reuses the actual Theseus graph writer, exact typed row verification, and bounded MCP graph reader.

## Existing reusable tests

From the repository root, with the existing gateway environment (see `gateway/README.md`):

```sh
PYTHONPATH="$PWD:$PWD/src" gateway/.venv/bin/python -B -m unittest discover \
  -s research/stateless-serving -p 'test_layerbase*.py' -v
PYTHONPATH="$PWD:$PWD/src" gateway/.venv/bin/python -B -m unittest discover \
  -s research/stateless-serving -p 'test_remote_frontier.py' -v
```

- `test_layerbase_intake.py`: exact nodes/typed edges/metadata parity, transaction and post-commit verification, refusal of partial/ambiguous targets.
- `test_layerbase_runtime.py`: TLS settings, connection lifecycle and catalog selection.
- `test_remote_frontier.py`: actual graph read query contract and projection identity.
- `test_layerbase_reader_acceptance.py`: offline qualification of the harness itself, including false-positive permission/authentication failures. These are not provider authorization tests.

## Live test (provider-owned disposable environment only)

Use a new empty **disposable** database with two independently managed logins sharing the same pooled PGWire host, port and database name. Never use an existing Theseus graph database or a production database. The harness neither provisions nor rotates logins and does not alter provider settings. It creates at most 12 compact graph tables in that disposable database (three per generation); they remain for the rotation checks. Delete the disposable database through your normal provider tooling after the test. Do not retry a partially completed phase on the same run ID; use a new disposable target/run. No database cleanup is performed automatically. Before the first write, the producer checks for any visible non-system table or view, including other schemas, and fails closed on a nonempty result or inspection error. This inventory check supplements the explicit disposable-target designation; it cannot establish ownership, provider-wide emptiness or exclusion of concurrent changes. Use an isolated target exclusively for the test.

Python 3.12 with the existing locked PGWire dependencies:

```sh
python3.12 -m venv .venv-reader-test
.venv-reader-test/bin/python -m pip install --require-hashes \
  -r research/portable-journal/requirements.lock
export PYTHONPATH="$PWD:$PWD/src"
```

Inject `LAYERBASE_TEST_WRITER_DSN` and `LAYERBASE_TEST_READER_DSN` via your normal secret environment, using the pooled endpoint. Do not put credentials in the shell history or reports. Set `TEST_DB` to the exact database name from the URLs. Generate one run identifier and reuse it for all phases:

```sh
RUN=$(python3 -c 'import uuid; print(uuid.uuid4().hex)')
.venv-reader-test/bin/python -B research/stateless-serving/layerbase_reader_acceptance.py \
  --phase initial --run "$RUN" --disposable-database "$TEST_DB" \
  --apply-disposable-fixture > initial.json
```

Expected: generations 1 and 2 published by the writer; exact typed node/edge and metadata parity through the reader on new connections; MCP adapter reads the correct forward frontier of each generation without redeploying. Writer verifies the committed fixture after each attempted reader INSERT, UPDATE and DELETE. Permission SQLSTATE `42501` or `25006` is required; syntax/network failures are **not** accepted as a denial. Each probe uses a separate reader transaction and rolls back. The harness deliberately does not attempt writes to arbitrary tables, DDL, external I/O or general SQL security fuzzing.

Next rotate only the reader login through your control plane; keep the producer DSN and endpoint unchanged. Supply the previous reader DSN as `LAYERBASE_TEST_RETIRED_DSN`, replace `LAYERBASE_TEST_READER_DSN` with its new value, then run:

```sh
.venv-reader-test/bin/python -B research/stateless-serving/layerbase_reader_acceptance.py \
  --phase reader-rotated --run "$RUN" --disposable-database "$TEST_DB" \
  --prior-pass-receipt initial.json --apply-disposable-fixture > reader-rotated.json
```

Expected: old reader credential rejected on a fresh pooled connection, both current logins see generation 2, unchanged producer publishes generation 3, rotated reader sees it and cannot write. Next rotate only the producer, leaving the new reader DSN unchanged; set the retired DSN to the previous producer DSN and replace only the writer DSN. Run:

```sh
.venv-reader-test/bin/python -B research/stateless-serving/layerbase_reader_acceptance.py \
  --phase producer-rotated --run "$RUN" --disposable-database "$TEST_DB" \
  --prior-pass-receipt reader-rotated.json --apply-disposable-fixture > producer-rotated.json
```

Expected: old producer credential rejected, both current logins see generation 3; rotated producer publishes generation 4, unchanged reader sees it and cannot write. The old and current rotated DSNs must refer to the same login and endpoint but different passwords. The operator must preserve the nonrotated credential unchanged across phases; the harness does not persist secret hashes or manage the control plane. Old-login revocation requires authentication SQLSTATE `28000` or `28P01`. If a driver loses SQLSTATE during login, report `UNQUALIFIED` and correlate the rejected attempt with provider-side authentication evidence; do not treat a generic connection failure as revocation. This checks fresh pooled connections, not revocation of sessions already open before rotation.

Retain the original successful local JSON receipt for each phase. A rotation requires the immediately preceding PASS receipt with the same run and endpoint/login binding, exact synthetic generation identities and counts, and all required denial results; the initial receipt must confirm empty admission. Check the preceding command exited successfully before rotating. Do not edit or fabricate receipts; this is a trusted local operator continuity check, not signed provider attestation.

The report is sanitized JSON with per-generation counts, identity, reader denial SQLSTATEs and phase status. It contains no DSNs, passwords or source data. Exit zero is PASS for that phase only. `UNQUALIFIED` or nonzero exit means investigate on the disposable target. The suite does not establish a general read-only security proof. No results here grant corpus publication authority.
