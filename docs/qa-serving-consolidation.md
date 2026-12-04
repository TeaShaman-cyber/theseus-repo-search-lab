# QA scope after serving consolidation (#123)

The deployed serving code and core must share one reviewed source lineage.
Research experiments and live deployment receipts remain separate from the
canonical code. No authorization, deployment aliases or corpus authority changes.

| Check | Scope / policy |
| --- | --- |
| Native unittest | Core Python 3.11, separate gateway + stateless serving Python 3.12, real disposable PostgreSQL fixture; fixed exact commit in CI |
| Ruff 0.16.8 | Existing rules for core src/scripts/tests (py311) and identical rules for gateway/serving/journal (py312) |
| Mypy 2.3.1 | Core src/scripts (86 files, py311) and gateway/serving/journal (32 non-test files, py312); both fail the heavy endpoint on diagnostics; external missing imports remain ignored |
| CRAP / coverage | Core + serving + journal tracked non-test Python, separate runtime measurements plus actual prepared replay/stage, exact combined inventory; operator-only probes may have zero coverage |
| SonarCloud | Actual gate awaited; existing profiles Python Sonar way extended, JSON/PLSQL/shell/YAML Sonar way core; coverage exclusions only outside measured inventory, no rule suppression |
| Biome 2.6.6 / strict JSON | Tracked JSON, decoded-key uniqueness, native parser conformance via pinned JSONTestSuite; formatter intentionally off |
| Workflow/shell | Pinned jactionlint, zizmor and ShellCheck; include journal fixture |
| Dependencies | Hash-locked core QA, gateway and journal inputs; lock export parity |
| Mutation | Existing bounded normalizer experiment (#62/#66); not full serving mutation coverage |

SonarCloud main baseline observed 2026-12-03: actual gate ERROR (new security
rating C; required A), new coverage 87.4%, total measured coverage 76.1% and
branch coverage 69.0%. The historical scanner success alone did not attest a
passing gate. Existing security findings require separate evidence-based triage;
no rule or issue status was changed to obtain green. The installed profile is
not a claim that every rule finding is a real defect.

Excluded from this integration gate: unrelated research branches and archived
implementations, full Lean corpus producer builds, live cloud calls and theorem
proof certification. Keep their respective explicit acceptance workflows.

## Consolidation qualification, 2026-12-03/04

- Codex P2: prepared replay now binds clean exact Git revision and SHA-256
  inventory of tracked runtime code to staging; old/missing/modified receipts
  fail closed. Five focused regression tests and hosted staging at 98b37ea
  passed; no deployment.
- Coverage reconciliation: 98b37ea had replay and staging at zero in the
  native-suite report although separate integration CI exercised them. Actual
  measured replay/staging coverage was 94.1%/85.4% (line+branch coverage.py
  proxy). At 35a1d57 the same Sonar gate reported 60.5% new coverage, up from
  47.8% before integration measurement; 80% required. Other gate conditions
  passed. No changed coverage exclusions or reduced gate threshold. Independent
  canary retained; repeated fixture preparation is deliberate until workflow
  consolidation is qualified. Remaining operator probes and runtime branches
  need behavior-based coverage, not arbitrary exclusion.
- Exact Ruff 0.16.8 and Mypy 2.3.1 lock reproduced. Initial serving-only mypy
  baseline: 14 diagnostics in eight files, 32 source files checked. After
  explicit contracts and boundary guards: core 86 and serving 32 files pass;
  test of failure propagation protects the added serving Mypy CI lane.
- Mutation PR #65 remains open; its historical normalizer-only 193 killed /
  18 survived / 211 total is not an accepted current serving measurement.

### Historical operator verifier consolidation

Five historical Preview verifiers now share the same explicit RPC client.
Imports do not require environment configuration or open a connection.
Historical deployment targets, scenario assertions and expected digests are
retained. Seven offline tests cover import safety, three successful scenario
fixtures, mismatched trace identity and digest rejection (including rejection
before the historical feedback step). Full positive replay of both pinned
historical digests and direct transport-contract tests remain outstanding.
These fixtures do not establish live deployment parity.

The historical operator CLI now reports a nonzero failure via exceptions
rather than the former specialized exit codes 2/3/4 in two scripts; no
repository consumer of those exit codes was found. Scenario assertions
still require a normal, non-optimized Python interpreter.
