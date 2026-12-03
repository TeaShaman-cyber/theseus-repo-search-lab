# QA scope after serving consolidation (#123)

The deployed serving code and core must share one reviewed source lineage.
Research experiments and live deployment receipts remain separate from the
canonical code. No authorization, deployment aliases or corpus authority changes.

| Check | Scope / policy |
| --- | --- |
| Native unittest | Core Python 3.11, separate gateway + stateless serving Python 3.12, real disposable PostgreSQL fixture; fixed exact commit in CI |
| Ruff 0.16.8 | Existing rules for core src/scripts/tests (py311) and identical rules for gateway/serving/journal (py312) |
| Mypy 2.3.1 | Existing core src/scripts profile; serving typing gap must be measured independently before expanding a hard gate |
| CRAP / coverage | Core + serving + journal tracked non-test Python, separate runtime measurements, exact combined inventory; operator-only probes may have zero coverage |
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
