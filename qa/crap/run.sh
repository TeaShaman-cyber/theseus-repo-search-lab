#!/bin/sh
set -eu
# Keep the read-only producer token out of ordinary unit and journal tests.
prepared_token=${RS_PREPARED_TOKEN-}
unset RS_PREPARED_TOKEN
cd "$(git rev-parse --show-toplevel)"
out=$(realpath "${1:?fresh output directory required}")
: "${CRAPPER_SOURCE:?path to pinned crapper checkout required}"
test "$(git -C "$CRAPPER_SOURCE" rev-parse HEAD)" = fdd0c01387e4211c74b23c2cdd11c06d90883838
test -z "$(git -C "$CRAPPER_SOURCE" status --porcelain)"
test -z "$(git status --porcelain --untracked-files=no)"
mkdir -p "$out"
test -z "$(ls -A "$out")"
export COVERAGE_RCFILE="$out/coverage.ini"
cat >"$COVERAGE_RCFILE" <<CFG
[run]
branch = True
source = src,scripts,gateway,research/stateless-serving,research/portable-journal
omit = */test_*.py,*/tests/*
patch = subprocess
parallel = True
relative_files = True
data_file = $out/.coverage
CFG
export PYTHONPATH="$CRAPPER_SOURCE/src"
python -m unittest discover -s qa/crap -v
export PYTHONPATH="$PWD/src"
python -m coverage run -m unittest discover -s tests -p 'test_*.py' >"$out/tests.log" 2>&1 || {
    cat "$out/tests.log"
    exit 1
}
tail -5 "$out/tests.log"
# Use the same coverage version in the independently locked serving runtime.
coverage_pin=$(grep '^coverage==' qa/crap/requirements.txt)
UV_PROJECT_ENVIRONMENT="$out/gateway-venv" uv sync --project gateway --locked --no-build --python 3.12
uv pip install --python "$out/gateway-venv/bin/python" --no-deps "$coverage_pin"
export PYTHONPATH="$PWD:$PWD/src"
"$out/gateway-venv/bin/python" -m coverage run -m unittest discover -s gateway -p 'test_*.py' >"$out/gateway-tests.log" 2>&1 || {
    cat "$out/gateway-tests.log"; exit 1;
}
"$out/gateway-venv/bin/python" -m coverage run -m unittest discover -s research/stateless-serving -p 'test_*.py' >"$out/serving-tests.log" 2>&1 || {
    cat "$out/serving-tests.log"; exit 1;
}
RS_MEASURE_COVERAGE=1 research/portable-journal/run_fixture.sh >"$out/journal-tests.log" 2>&1 || {
    cat "$out/journal-tests.log"; exit 1;
}
tail -5 "$out/gateway-tests.log"
tail -5 "$out/serving-tests.log"
tail -5 "$out/journal-tests.log"
# Measure the real prepared replay/stage, not only their unit tests. Do not
# inject coverage into the deliberately isolated consumer subprocess; replay
# its verified fixture again through canonical source for the coverage witness.
printf '%s\n' 'Prepared coverage not requested (local native tests only)' >"$out/prepared-tests.log"
if [ -n "${RS_PREPARED_DUCKDB:-}" ]; then
    test -x "$RS_PREPARED_DUCKDB"
    sed '/^patch = subprocess$/d' "$COVERAGE_RCFILE" >"$out/coverage-prepared.ini"
    (
        export COVERAGE_RCFILE="$out/coverage-prepared.ini"
        py="$out/gateway-venv/bin/python"
        PATH="$(dirname "$RS_PREPARED_DUCKDB"):$PATH" "$py" -m coverage run -m unittest tests.test_graph_csv_values -v || exit 1
        GH_TOKEN="$prepared_token" "$py" -m coverage run research/stateless-serving/replay.py --stage "$out/prepared" --duckdb "$RS_PREPARED_DUCKDB" || exit 1
        unset GH_TOKEN
        "$py" -m coverage run research/stateless-serving/replay.py --stage "$out/prepared/runtime" --consume || exit 1
        "$py" -m coverage run research/stateless-serving/stage_preview.py --prepared "$out/prepared" --out "$out/upload" --journal || exit 1
        test "$(cat "$out/upload/journal/revision.txt")" = "$(git rev-parse HEAD)"
    ) >"$out/prepared-tests.log" 2>&1 || { cat "$out/prepared-tests.log"; exit 1; }
    tail -1 "$out/prepared-tests.log"
fi
printf '%s\n' 'PostgreSQL coverage not requested' >"$out/postgres-tests.log"
if [ "${RS_POSTGRES_MEASURE:-0}" = 1 ]; then
    (
        test "$(git rev-parse HEAD)" = "$EXPECTED_SHA" || exit 1
        # Retain exact pinned wheels and run the same canary as the parity job.
        uv pip install --python "$out/gateway-venv/bin/python" --require-hashes -r research/portable-journal/requirements.lock || exit 1
        py="$out/gateway-venv/bin/python"
        PYTHONPATH="$PWD/src:$PWD/research/stateless-serving:$PWD/research/postgres-postings" \
            "$py" -m coverage run -m unittest discover -s research/postgres-postings -p test_workbench_reader_profile.py || exit 1
        PYTHONPATH="$PWD/src:$PWD/research/stateless-serving:$PWD/research/postgres-postings" \
            "$py" -m coverage run -m unittest discover -s research/postgres-postings -p test_runtime_scorer_pushdown.py || exit 1
        PYTHONPATH="$PWD:$PWD/src:$PWD/research/stateless-serving:$PWD/research/postgres-postings" \
            "$py" -m coverage run -m unittest discover -s research/postgres-postings -p test_native_fts_reader.py || exit 1
        PYTHONPATH="$PWD:$PWD/src:$PWD/research/stateless-serving:$PWD/research/postgres-postings" \
            "$py" -m coverage run -m unittest discover -s research/postgres-postings -p test_prepare_candidate.py || exit 1
        PYTHONPATH="$PWD:$PWD/src:$PWD/research/stateless-serving:$PWD/gateway" \
            GH_TOKEN="$prepared_token" "$py" -m coverage run research/postgres-postings/generation_canary.py || exit 1
    ) >"$out/postgres-tests.log" 2>&1 || { cat "$out/postgres-tests.log"; exit 1; }
    tail -1 "$out/postgres-tests.log"
fi
python -m coverage combine
python -m coverage lcov -o "$out/python.lcov"
python -m coverage json -o "$out/python.json"
export PYTHONPATH="$CRAPPER_SOURCE/src"
python qa/crap/report.py --root "$PWD" --python-lcov "$out/python.lcov" --output "$out/report.json" >"$out/summary.txt"
cat "$out/summary.txt"
# Cobertura for Sonar: retain the same measured data and repository-relative filenames.
# Preserve source discovery, including zero-coverage modules.
python qa/crap/sonar_scope.py --evidence "$out" --expected-sha "$(git rev-parse HEAD)" --export
