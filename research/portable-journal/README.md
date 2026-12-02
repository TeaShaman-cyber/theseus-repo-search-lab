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

## Protected Vercel → Neon live acceptance

Native Neon password reset for the original NOLOGIN writer returned HTTP
422. Instead the provider created `repo_search_journal_runtime` with
read_only access to the dedicated schema. The newly generated credential
was sent directly to the Vercel Sensitive variable
`REPO_SEARCH_JOURNAL_PASSWORD` (Preview only), without exposing its value
in output or Git. SQL membership `GRANT repo_search_journal_writer TO
repo_search_journal_runtime WITH INHERIT FALSE, SET TRUE` was verified:
no admin option, no direct insert, no mutation rights; explicit SET ROLE
allows inserts only through the existing writer. The runtime verifies
database and current role on every connection. No account/admin credentials
are present in the deployed application.

First live Preview query returned a search result but journal UNAVAILABLE;
independent Neon counts remained zero. Native Neon SQL verified the login
and role transition. A second diagnostic Preview classified the connection
failure as TLS_CERTIFICATE without exposing driver messages. Replaced
system trust-store lookup with pinned certifi 2026.11.20 CA bundle; kept
verify-full, channel binding required, exact host and connection timeout.

Source 2698c22592f59775ac609b68fa9c757a7488a8dd, deployed protected Preview
dpl_5CDZyuwPinX4X9tKWB6UBUsG9d56. Ten real authenticated MCP calls returned
HTTP 200: exact search/context/miss parity, request persistence, feedback
RECORDED, duplicate UNCHANGED, exact private readback, redacted review.
First initialize 1964ms, subsequent calls 104–359ms. Independent Neon SQL
confirmed exactly three request records with this revision and one feedback
record linked to the miss. Feedback 8990f7bcd3b4a0d12c7303807e0a19d8;
the note is explicitly SYNTHETIC_ISSUE162_PROTECTED_PREVIEW_ACCEPTANCE.
Retain these three synthetic requests and one marked feedback as bounded
test evidence, not genuine retrieval feedback or ranking input; exclude
them from any future production review/migration. Do not repeat this
write-bearing canary merely to check availability. The verifier
research/stateless-serving/verify_journal_preview.py records the acceptance
procedure and uses the same project's temporary operator OIDC. It is not
a ChatGPT private OAuth acceptance test.

Local 11 PostgreSQL tests, five Preview tests and 39 original MCP tests
passed. Earlier independent CI at 72c8a17 succeeded all three jobs. No
production promotion, no change to other projects or real feedback.
All Deployment Protection remains enabled and bypass count is zero.
Current disposition: HOSTED_JOURNAL_VERIFIED for the two-corpus research
Preview; full federation, ChatGPT OAuth and Grafana automatic export
remain separate acceptance items.
