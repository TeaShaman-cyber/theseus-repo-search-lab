# #435 — qualify historical Semgrep witness, not a blocking rule
Related cookbook #64/#72 and Repo Search #57/#175. Semgrep CE 1.188.0
(https://pypi.org/project/semgrep/1.188.0/), isolated /tmp uv venv
Python3.12.3, 67 installed distributions, 348MiB reported by du (human
units). Observed dependency versions in requirements-observed.txt
(not a hash-pinned lock, no production dependency admission). Local
YAML rules, metrics disabled, version check disabled, one job, no
remote rule config or SaaS account. No claim of OS-enforced offline
execution. See https://semgrep.dev/blog/2022/demystifying-taint-mode/.

Two intentionally broad experimental taint rules:
- cli-direct-file-read: sys.argv[...] as source and Path read_text,
  read_bytes, open path as sinks. CE intra-function analysis is a
  limitation: before #433 worker receives CLI arg through function call.
- parameter-file-read: function parameter as source regardless of
  caller authority, same sinks. Advisory only; this deliberately
  over-approximates untrusted inputs.

Real known training case, exact original source bytes:
git show bfd57ec:research/shared-fingerprint/measure.py > before/measure.py
git show a626b90:research/shared-fingerprint/measure.py > after/measure.py
No code executed from these snapshots. Single-file scans --no-git-ignore,
--config rules.yml --metrics=off --disable-version-check --json --jobs 1.
Both scans had one file and zero analyzer errors. Before: direct rule
misses, parameter rule reports line24. After: neither reports.
This is training/replay, not independent recall estimate.
Five generic controls: direct argv read and parameter read positive;
fixed constant read negative; caller-authorized file read and constant
catalog mapping negative; parameter rule reports the latter two, despite
no demonstrated defect. See controls.json; control line numbers correspond
to controls.py as scanned, not subsequent formatting.

Real broad scan: exact clean candidate 2959b80896f4679b4b4f7de229878ee63e1c34fe
in the L0 branch, src scripts tests research gateway, normal Semgrep
file selection (199 actual scanned files; not whole tracked repository).
Same two rules, --jobs 1, three complete invocations; 99 parameter
signals and no direct-argv signals. No errors. Per-directory counts:
scripts56, src27, research14, gateway2. Median3815.514ms, largest child
peak131636KiB (not concurrent process tree peak), Python/CLI startup
included; installation excluded. See repo-summary.json for paths, lines
and raw timings. Seed435 sample of eight signals inspected: ordinary
descriptor integrity compare, CLI comparison input, fact loader,
JSON loader, PostgreSQL receipt reader, accepted catalog loader,
receipt/raw-depgraph reader, cache receipt loader. None is a confirmed
new defect; not a full triage or proof of safety.
First fixed case and controls are chosen, not representative; no
universal precision/recall claim or comparison against commercial engine.

Disposition: NOT_ADMITTED as L0/blocking rules. Broad parameter source
finds known historical bug but too little authority context and too much
untriaged noise; direct argv rule misses cross-function known case.
Next qualify bounded project-specific source/sink contracts with genuine
held-out historical pairs, explicit authorized local readers and known
input-boundary expectations, only if a remaining gap is evidenced.
Prefer existing Ruff for I001, executed-test receipts for native skips,
behavior/property/mutation for NULL cases; these are not Semgrep problems.
No changes to production code, existing QA gates, service or credentials.

The temporary experiment install is disposable. Rules, raw aggregate
evidence and observed versions are preserved here, no binary or model
artifact stored. Reproduction requires separately installing exact
Semgrep version and matching observed dependencies; verify rule SHA.
