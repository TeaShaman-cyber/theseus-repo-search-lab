# Advisory change-risk measurement (#246)

CRAP (Change Risk Anti-Patterns), originally by Alberto Savoia and Bob Evans:
[This Code is CRAP](https://testing.googleblog.com/2011/02/this-code-is-crap.html).
Score = CC²(1 − T)³ + CC. The original uses basis-path coverage; this report
is a proxy using LCOV branch opportunities within each function span, falling
back to line opportunities only when no branches are available. Missing
opportunities stay UNKNOWN. Nested spans and same-line functions can overlap;
the pinned parser determines complexity and spans. Do not equate branch/line
scores or score >30 with defects. Do not split functions to game the metric.

Aligned with theseus-session-search-lab#351, theseus-dreaming-worker#128 and
theseus-public-observatory#55. Native unittest stays unchanged. Scope: tracked
Python under src, scripts, gateway, research/stateless-serving and
research/portable-journal, excluding test files and unrelated research/archive;
core tests run on Python 3.11, serving and disposable journal tests on 3.12.
Live operator probes can have zero native coverage; not Lean corpora, SQL
coverage, live cloud calls, or mutation executions. Subprocess
coverage is enabled; exact relative source inventory must match. Hosted
measurement also runs the actual prepared replay, replays its verified fixture
through canonical source, and stages the exact revision under coverage. The
isolated consumer subprocess remains free of coverage injection. The ordinary
MCP canary stays independent until CI consolidation is separately qualified. A zero means
the measured suite did not exercise those opportunities, not that production
code is unused or untested by separate hosted integration runs.

The advisory workflow runs on PRs and manual dispatch, on exact PR head.
JSON report, text summary, LCOV, raw coverage JSON and test log retained for
14 days. Test/tool failures are visible; no mandatory CRAP score threshold or
branch protection change. No runtime dependency or production credentials.

Local reproduction: Python 3.11 in an isolated venv plus uv 0.13.7, Python
3.12 and a disposable loopback Docker fixture, install
qa/crap/requirements.txt, clone the crapper analyzer at exact commit
fdd0c01387e4211c74b23c2cdd11c06d90883838, set CRAPPER_SOURCE to that clean
checkout. Run sh qa/crap/run.sh with a fresh absolute output directory from
a clean tracked checkout. Do not reuse an existing coverage directory. For
prepared integration coverage, use `tools/ci/install-duckdb` and set
`RS_PREPARED_DUCKDB` to its executable; optional `RS_PREPARED_TOKEN` is a
read-only GitHub token for accepted artifact retrieval only. Without that
executable the local run measures only the native suites, not full hosted
coverage. No exclusions or thresholds change.

## Initial baseline

Exact source 2d40f45c50d831623653bb6ad1447367753d396a, Python 3.11.18,
707 native tests PASS, 46 combined coverage fragments. 69 tracked files,
532 units (337 branch, 185 line, 10 UNKNOWN Protocol stubs), 36 scores >30
(15 runtime src, 21 scripts). Statement coverage 6601/8650 = 76.31%;
branch coverage 2018/3084 = 65.43%. Original report SHA256
3fc66ccfc87a48dff351ed9d7b7749691ed74612eee1b542563b4e5af51c214f.
Evidence and provenance in #246.

| Function | CC | Branch opportunities covered | CRAP proxy |
|---|---:|---:|---:|
| KustoClient.query | 13 | 0/6 | 182 |
| load_artifact | 89 | 98/112 | 104.47 |
| _validate_authority_receipt_bytes | 37 | 27/42 | 99.36 |
| Turso query_rows | 17 | 6/16 | 87.56 |
| coverage_report | 39 | 34/48 | 76.74 |

Highest script scores: materialize_kusto_graph main (2256) and
riemann_compressed_cache main (1190), both unexercised by the measured
suite. Inspect hosted integration evidence separately. First debt slice:
offline transport error/response contracts for Kusto and Turso; then
artifact validation complexity. Compare with normalizer mutation backlog
#66; coverage does not establish assertion quality. Keep the current QA
and accepted-artifact gates unchanged.

## SonarCloud advisory integration (#272)

The same measured native test run exports Cobertura XML (repository-relative
paths), LCOV, and the CRAP report. The Sonar job consumes those artifacts on
the exact commit; it verifies source SHA and XML file inventory before scan.
Coverage exclusions apply only to files outside the measured Python scope,
not static analysis. The scanner waits for the actual Sonar quality gate; a failed gate is not a
successful CI result. No remote branch protection or quality-profile changes. PR/main/manual triggers match
the previous automatic analysis coverage. The scanner runs in its own job
using short-lived project OIDC, never on external fork PRs.

Activation: verify the organization already permits GitHub secretless
analysis; disable automatic analysis for this project only, set the GitHub
repository variable SONAR_CI_ENABLED=true, run the workflow and verify Sonar
analysis revision and imported coverage. If scan or coverage import fails,
unset the variable and restore automatic analysis. No persistent token or paid
plan is required. Do not interpret missing/failed Sonar data as a green
quality result. Follow #272 for measured rollout evidence.
