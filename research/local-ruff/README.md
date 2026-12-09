# L0 changed-file Ruff feedback (#435)
Restore the verification ladder from marcopolo-cookbook #22/#64 without
replacing full Heavy Python. The actual CI import-order failure in PR #426
(I001, head 4e1e17d, corrected cef1996) was preventable using existing Ruff.
Repo Search #57 retired historic Ruff debt; #175 delegated general checks to
standard tools. No change to those L1 gates or runtime dependencies.

Use python3 scripts/check_changed_python.py from the worktree root (or any
subdir). Baseline origin/main, override THESEUS_DEV_BASE_REF with an exact
known local ref for development/historical replay. Select committed diff
from merge base, index, working tree and nonignored untracked Python files.
NUL-safe Git paths, deduplicate, skip missing/deleted/non-file/symlink entries.
Check working-tree contents (not separately linting staged bytes).
Same isolated Ruff defaults and B904,B905,PT018,RUF005,SIM105 as Heavy
Python; Python 3.12 for its existing serving/journal/postgres scopes, 3.11
otherwise (including changed research files outside existing L1 scopes).
No auto-fix. NO_PYTHON distinct from PASS. Direct endpoint returns nonzero
for missing tool/baseline. dev/check invokes when local tool/ref available;
explicit UNAVAILABLE otherwise so minimal existing hosted canonical QA does
not acquire new install dependency; pinned hosted Heavy Python remains
authoritative. No claim that unavailable check ran. No auto-install.

Four new tests for file selection (committed, staged, unstaged, untracked,
renamed, deleted, research, non-Python), empty selection, missing Ruff and
failure propagation. RED missing module, initial GREEN attempt identified
mocked subprocess.run also intercepting git via check_output; fixed test
isolation. Four tests PASS; dev/check1241 PASS, SpecD6 PASS; Heavy Python
both Ruff and Mypy scopes PASS. Local Ruff0.17.6; hosted lock remains0.16.8.
No new package or full repository lint scope change.

Actual historical replay in a disposable detached Git worktree with exact
4e1e17d and cef1996 trees, baseline fe13e75, same new script outside checkout,
THESEUS_DEV_BASE_REF=fe13e75. Five samples per revision; historical I001
fails all5, corrected revision passes all5, 6 changed Python paths.
Medians 73.049 and86.638ms include Python/Git/Ruff startup. Raw historical.json.
First attempt copied only the historical file to an empty repository;
it incorrectly passed because Ruff import classification lacked repository
context. Exact worktree replay corrected that experimental mistake. All
temporary worktrees removed. No performance guarantee beyond this pilot.
No Semgrep/Semdup promotion, no product or Neon changes.

## Exact-head review correction
CI Sonar reported new coverage75.4% (threshold80), repeated diff filter
literal S1192, Codex questioned I001 default selection. Actual historical
replay was valid: direct isolated only-import-order probe on local0.17.6
and CI hash-pinned0.16.8 both rejected I001 with original flags. Codex's
reported defaults do not match these observed binaries; nevertheless
select I001 explicitly to avoid relying on default drift. Actual integration
test rejects import order then accepts fix, invoked from existing hosted
Heavy Python endpoint as well as local tests where Ruff present.
Three added tests cover explicit rule, both target profiles, main's
missing baseline and no-change path, actual Ruff. RED explicit rule
assertion before correction, GREEN7/7 with pinned0.16.8. Shared diff-filter
constant removes S1192 duplication. Focused branch coverage using existing
coverage7.13.5 pin in disposable venv:43/44 statements,13/14 branches
(96.55% combined); missing CLI __main__ line only. Not a hosted Sonar
result. Full local dev/check1244 PASS, Heavy Python PASS. No gate
suppression or new permanent install. Historical timings in original
receipt unchanged and tied to original flags and exact tool version.
