#!/bin/sh
set -eu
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
python -m coverage combine
python -m coverage lcov -o "$out/python.lcov"
python -m coverage json -o "$out/python.json"
export PYTHONPATH="$CRAPPER_SOURCE/src"
python qa/crap/report.py --root "$PWD" --python-lcov "$out/python.lcov" --output "$out/report.json" >"$out/summary.txt"
cat "$out/summary.txt"
# Cobertura for Sonar: retain the same measured data and repository-relative filenames.
# Preserve source discovery, including zero-coverage modules.
python qa/crap/sonar_scope.py --evidence "$out" --expected-sha "$(git rev-parse HEAD)" --export
