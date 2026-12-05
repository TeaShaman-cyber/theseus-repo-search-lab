# QA scope after serving consolidation (#123)

The deployed serving code and core must share one reviewed source lineage.
Research experiments and live deployment receipts remain separate from the
canonical code. No authorization, deployment aliases or corpus authority changes.

| Check | Scope / policy |
| --- | --- |
| Native unittest | Core Python 3.11, separate gateway + stateless serving Python 3.12, real disposable PostgreSQL fixture; fixed exact commit in CI |
| Ruff 0.16.8 | Existing rules for core src/scripts/tests (py311) and identical rules for gateway/serving/journal (py312) |
| Mypy 2.3.1 | Core src/scripts (87 files, py311) and gateway/serving/journal (33 non-test files, py312); both fail the heavy endpoint on diagnostics; external missing imports remain ignored |
| CRAP / coverage | Core + serving + journal tracked non-test Python, separate runtime measurements plus actual prepared replay/stage, exact combined inventory; operator-only probes may have zero coverage |
| SonarCloud | Actual gate awaited; existing profiles Python Sonar way extended, JSON/PLSQL/shell/YAML Sonar way core; coverage exclusions only outside measured inventory, no rule suppression |
| Biome 2.6.6 / strict JSON | Tracked JSON, decoded-key uniqueness, native parser conformance via pinned JSONTestSuite; formatter intentionally off |
| Workflow/shell | Pinned jactionlint, zizmor and ShellCheck; include journal fixture |
| Dependencies | Hash-locked core QA, gateway and journal inputs; lock export parity |
| Mutation | Manual pinned normalizer lane merged in #315; canonical run 47319036257: 194 killed / 17 survived / 211 total; #66 retains survivors; not full serving mutation coverage |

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
- Historical mutation PR #65 was superseded by merged #315. Main run
  47319036257 verified the bounded normalizer lane; see #66 for survivors.

### Historical operator verifier consolidation

Five historical Preview verifiers now share the same explicit RPC client.
Imports do not require environment configuration or open a connection.
Historical deployment targets, scenario assertions and expected digests are
retained. Seven offline tests cover import safety, three successful scenario
fixtures, mismatched trace identity and digest rejection (including rejection
before the historical feedback step). Offline transport-contract tests and positive synthetic journal and two-source
scenarios now pass. Live replay of the pinned historical digests remains
outstanding; synthetic fixtures use independently computed fixture digests.
These fixtures do not establish live deployment parity.

The historical operator CLI now reports a nonzero failure via exceptions
rather than the former specialized exit codes 2/3/4 in two scripts; no
repository consumer of those exit codes was found. Scenario assertions
still require a normal, non-optimized Python interpreter.

- At 221309b Sonar new coverage reached 79.4%, duplication 0.4%, other gate
  conditions passed. Eight additional offline graph integrity, runtime identity
  and group parity tests pass (90 serving tests total). No coverage exclusions
  or thresholds changed. Hosted gate on the next revision is pending.

## Advisory CodeRabbit integration (#333)

The repository V3 configuration follows the [Theseus adoption recipe](https://github.com/TeaShaman-cyber/theseus-research/blob/main/docs/qa/coderabbit-rollout.md). Scoped instructions and the warning-only behavior-evidence check reuse the SEARCH-ONLY contract, evidence grades, producer/consumer boundary and existing QA. They assess repository-visible assertions, not proof validity, test execution, live availability or deployment eligibility. Existing required checks, SpecD scope, measured CRAP and separate corpus acceptance remain unchanged. Installation and free-mode confirmation are separate owner-authorized steps. No donor-specific AST rule is introduced without a demonstrated local gap.
