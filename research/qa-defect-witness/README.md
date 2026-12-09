# #435 — defect-first tool comparison, not analyzer accumulation
Follow owner goal correction. No Semdup, embeddings, new mandatory gate,
provider change or production dependency. Existing mutation-test uses
Mutmut3.8.0, pyproject only_mutate normalize.py/test_normalize.py.
This experiment tests a different bounded real subject, not a full
canonical mutation endpoint run.

## Actual CI coverage artifacts
diff-cover12.0.0, actual advisory-crap/python.xml archived from:
431 red run48392878698 base47fc1f3 head2a6894e, green48397240237
base832601e head3bba338, restrict local_graph_cache.py.
437 red48418276845 base47605df head2959b80, green48419526329
base47605df headcc3caf4, restrict scripts/check_changed_python.py.
Exact Git diff base...head for relevant production file only.
diff-cover XML --diff-file DIFF --fail-under 80 --total-percent-float
--format json:OUTPUT, separate with/without --branch-coverage.
Branch mode counts partially covered lines as uncovered, not Sonar's
combined line/condition formula. 431 red line100% passes, branch50%
rejects; green100/100 passes. 437 red76.74/67.44 rejects, green95.45/90.91
passes. 145-254ms postprocessing single sample per mode; not coverage
collection time. Actual report/diff byte hashes in artifact-digests.json,
normalized outputs in diff-summary.json. No claim for omitted files or
for absent XML entries; a missing/empty report must not imply PASS.
Candidate worth evaluating for local focused branch coverage reporting.

## Real bounded mutation comparison
Actual unchanged subject/test bytes from cc3caf4 scripts/check_changed_python.py
and tests/test_changed_python.py; placed in disposable minimal Git project
with package init files and only one test module. Python3.12.3, two workers,
Ruff0.16.8 from existing hash lock, no external service/test credentials.
Fermut0.9.2 run file --tests tests --runner unittest --python VENV/bin/python
--jobs 2 --isolation copy --no-ty-filter --no-coverage --no-cache --no-history
--max-time 20 --timeout 5 --baseline-timeout 15 --json OUTPUT.
First run aborted baseline because private HOME incompatible with system
Ruff wrapper; installed hash-pinned Ruff in disposable venv without
disabling isolation or baseline. Green baseline,362 generated,176 reported,
148 killed/28 survived,0 timeout/error/skip/equivalent; 17.37s wall.
Mutmut3.8.0 source_paths=[scripts/check_changed_python.py],
pytest_add_cli_args_test_selection=[tests/test_changed_python.py],
run --max-children 2. First run pytest9.2.0 adapter _nodeid error,
zero completed mutants, invalid result. Replaced only pytest with
repository hash-pinned9.1.1; other observed dependencies in freeze,
not exact whole CI lock or Python3.11 runtime. 154/154 finished,
128 killed/26 survived,0 timeout/skip/error,9.58s wall. Mutmut exits0
with survivors; consume exported stats, not exit alone. Different
operator sets and runner modes; no cross-tool score/speed generalization,
no evidence of Fermut superiority. No incremental coverage/test-selection
comparison yet. Full original suite and historical NULL class not benchmarked.

Both tools report continue->break in py312 dispatch; Mutmut
x_check__mutmut_36, Fermut line45 break-continue-swap. Both also
report unasserted status text; Fermut additionally flags untested profile
prefixes. New PR437 test_only_py312_paths_are_checked covers four profile
paths separately; original passes and injected exact continue->break
fails all four subtests in scratch. This is demonstrated test weakness,
not a latent defect in the unmutated code. Independent CodeRabbit T
file type change reproduced RED on original ACMR, GREEN with ACMRT;
test real Git staged/unstaged/committed symlink->regular and reverse.
9 focused tests and dev/check1246 PASS after current base02bf3f0
merge; Heavy Python PASS before base merge, hosted rerun pending.
No claim all mutants killed after tests; only exact witnessed mutant retest.

Disposition: retain Mutmut; improve scope according to changed-risk
contracts rather than replace tool on this panel. diff-cover branch mode
promising; measure focused local coverage end-to-end before adoption.
No Opengrep/ty/PyFlow run in this iteration. No need to evaluate tools
without a remaining concrete defect class. All temporary installs removed.
