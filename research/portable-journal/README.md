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
