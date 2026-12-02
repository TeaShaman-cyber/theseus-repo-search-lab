# Portable operational journal research (#162 / #123)

Reuses the existing SQLite gateway's feedback schema and exact reference
algorithm. PostgreSQL candidate follows Session Search #232's separately
scoped append-only store pattern, not its existing database or credentials.
The runtime accepts a trusted connection factory; it does not provision,
migrate, mint credentials, sync local records, or silently fall back.
Database/role names are verified on each connection. This is a single
private owner journal, not a multi-tenant access-control design.

Run `research/portable-journal/run_fixture.sh` from the repository. It uses
a pinned PostgreSQL 17 image and locked psycopg binary wheels, synthetic
data only, ephemeral loopback test server and limited writer role.
The fixture uses trust authentication ONLY on that disposable local database.
The real provider must use separately authorized TLS-verified credentials.
Migration owner and runtime role must be separate, and the runtime role must
not have inherited write, DDL, ownership or privileged role memberships.

Seven integration tests cover exact SQLite/PostgreSQL feedback parity,
replay and fresh connections, concurrent replay, conflicts, invalid refs,
denied UPDATE/DELETE/TRUNCATE/DDL, database/role mismatch and sanitized
storage failures. Independent SQL counts after the fixture: four requests,
two feedback records; discarded with the fixture. The review query excludes
notes server-side; exact private reads retain them. Existing local gateway
tests remain unchanged (39 PASS).

Current disposition: LOCAL_POSTGRES_CONTRACT_VERIFIED,
HOSTED_JOURNAL_UNVERIFIED. Existing Neon project inventory showed no
dedicated Repo Search journal; do not mutate Session Search or Dreaming
projects. This branch is not production and does not change the current
Vercel Preview. No real feedback was exported. Next deployment acceptance
requires explicit dedicated database/role provisioning, TLS verification,
private MCP authorization and a genuine write/readback from the deployed
runtime. No shared production DB, global auth token or automatic migration.

## Dedicated hosted database (2026-12-02)

Owner authorized an isolated Neon project. Account-native Neon MCP was
used instead of the guest's Session Search-scoped proxy. Personal
organization `org-plain-river-00452194` is Free and had two projects
before provisioning. Session Search organization and databases are not
in this project's mutation scope.

- Project: `theseus-rs-feedback-issue162` / `patient-pond-99811769`
- Region: `aws-eu-central-1` (Frankfurt)
- Branch: `main` / `br-weathered-mountain-bg7anvb6`
- Compute: `ep-red-mountain-bg4gbfcy`, fixed 0.25 CU, PostgreSQL 17
- Database: `repo_search_feedback_issue162`
- Owner: `repo_search_journal_owner`
- Authorization role: `repo_search_journal_writer`, currently NOLOGIN

The first create request specified suspend_timeout_seconds=300 and was
rejected HTTP412 because changing that setting is not permitted on Free.
Independent inventory showed no project. The accepted create omitted
that setting; the returned suspend setting is provider default (0), not
a verified custom idle timeout. No plan change.

Versioned schema/grant statements were applied through the native SQL
transaction action, preceded by exact database and owner identity
verification. The role was created with the properties in create_writer.sql.
Independent PostgreSQL readback: role is NOLOGIN, NOSUPERUSER, NOCREATEDB,
NOCREATEROLE, NOINHERIT, zero memberships; schema USAGE true, CREATE false;
SELECT/INSERT true, UPDATE/DELETE/TRUNCATE false on both tables; zero
requests and feedback rows. The role has not been given login credentials
and the database is not yet attached to Vercel. No real records migrated.

Disposition: HOSTED_SCHEMA_AND_GRANTS_VERIFIED / HOSTED_RUNTIME_UNVERIFIED.
Next: scoped runtime authentication and genuine application-level
write/readback; retain the existing SQLite journal unchanged.
