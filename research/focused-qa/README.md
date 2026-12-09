# Focused local QA, complete cycle (#435)
Follow defect-first witness 06516fb, no new analyzer framework.
PR437 merged b4965be, 15/15 required checks green, reviewed fixes
(I001, Git type change) read back in main. This experiment on exact
detached b4965beed8a03125b16f78585d3c706a45d8c1f8, no product changes.
Python3.12.3, coverage7.13.5, diff-cover12.0.0, mutmut3.8.0,
pytest9.1.1, hash-pinned Ruff0.16.8, local DuckDB1.5.5.
Other observed dependencies not full CI lock.

## Full focused coverage cycle
Actual main source and test modules. From clean checkout, coverage run
--branch --include=FILE -m unittest -v MODULES, coverage xml,
diff-cover XML --diff-file DIFF --branch-coverage --fail-under 80
--total-percent-float --format json:OUTPUT. Each sample starts fresh
coverage file, includes Python/test/native startup, report conversion,
diff analysis, excludes dependency install and checkout. Three repetitions
each; not general latency distribution or full suite coverage.
Exact historical changed-file diffs retained as lossless base64 (Git patch whitespace preserved): graph 832601e...3bba338;
Ruff 02bf3f0...0d7641d. Same source file content on tested main.
Ruff tests.test_changed_python: 9 tests, none skipped, changed branch
coverage95.45%, wall median984.215ms.
Graph tests.test_local_graph_cache + tests.test_graph_csv_values:
15 tests, none skipped, changed branch coverage100%, median2404.788ms.
Full CI/Sonar scopes, coverage formulas and service canaries remain distinct.
Negative control: omit DuckDB location from PATH and run only eight
actual native graph tests; unittest exits0 with eight skipped, diff-cover
rejects measured zero coverage, total329.552ms. Real skip, no native work.
Second negative: Ruff XML with graph diff, no matching file in XML,
diff-cover exits0, total_num_lines=0 and total_percent_covered=100.
Therefore never infer success from diff-cover exit alone; require expected
file entries, nonempty executable-line denominator and expected required
tests actually executed; missing scope=NOT_QUALIFIED. No new required gate.
To reproduce copy measure.py to a private temp dir and decode each .diff.b64 with base64 -d to its original .diff filename there
alongside venv built with observed versions and a separate exact main
checkout as cwd; execute measure.py with venv Python. Output files fresh.
The benchmark itself checks requested scope, count and skips; the
missing-scope control separately demonstrated via diff-cover command above
using Ruff XML with graph.diff. Raw measured source retained.

## Existing Mutmut bounded selection
Same accepted main QA script and its nine tests; copy only these files
to disposable minimal project, package init files and pyproject:
[tool.mutmut]
source_paths = ["scripts/check_changed_python.py"]
pytest_add_cli_args_test_selection = ["tests/test_changed_python.py"]
Use pinned Ruff on PATH, PYTHONPATH=., mutmut run --max-children 2.
Full subject run 154 completed,129 killed,25 survived,8.885s.
Fresh mutants dir then mutmut run --max-children 2
'scripts.check_changed_python.x_check__mutmut_*' :55 completed,
41 killed,14 survived,5.457s. Identical 14 dispatch survivor IDs in
full and selective reports. Known shared continue->break mutant36
explicitly reported killed (see break-killed.txt). Selected stats still
reports total154 and skipped0; remaining99 not run, do not claim154 tested.
Only compare observed completed counts. One run per mode, not proof
of generalized speedup. Full module retains unrelated survivors,
no automatic threshold or whole-repository policy. Current canonical
mutmut endpoint remains untouched; selection by named relevant function
can be used during risky changes. No Fermut substitution. No new permanent
dependencies or added L0 mandatory work. Temporary checkout and tool venv
removed after preserving evidence.
