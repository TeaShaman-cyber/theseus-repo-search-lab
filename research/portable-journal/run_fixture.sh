#!/usr/bin/env bash
# Disposable, loopback-only synthetic database. Never point at a real journal.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
root="$PWD"
stage=$(mktemp -d)
cid=""
cleanup() {
  if [[ -n "$cid" ]]; then docker stop --time 5 "$cid" >/dev/null || true; fi
  rm -rf -- "$stage"
}
trap cleanup EXIT
uv export --project research/portable-journal --python 3.12 --locked --format requirements-txt --no-dev --no-emit-project --no-header | cmp - research/portable-journal/requirements.lock
UV_PROJECT_ENVIRONMENT="$stage/venv" uv sync --project research/portable-journal --python 3.12 --locked --no-build
image=postgres@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73
# Trust is fixture-only: no real data, ephemeral server, bound to loopback.
cid=$(docker run --rm -d --label theseus.issue=162 --label theseus.data=synthetic --memory=256m --cpus=1 --publish 127.0.0.1::5432 -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=repo_search_feedback_issue162 "$image")
for _ in $(seq 1 30); do
  if docker exec "$cid" pg_isready -h 127.0.0.1 -U postgres -d repo_search_feedback_issue162 >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$cid" pg_isready -h 127.0.0.1 -U postgres -d repo_search_feedback_issue162
docker exec "$cid" psql -X -v ON_ERROR_STOP=1 -U postgres -d repo_search_feedback_issue162 -c 'CREATE ROLE repo_search_journal_writer LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;'
for f in schema.sql grant_writer.sql; do
  docker exec -i "$cid" psql -X -v ON_ERROR_STOP=1 -U postgres -d repo_search_feedback_issue162 < "research/portable-journal/$f"
done
docker exec "$cid" psql -X -v ON_ERROR_STOP=1 -U postgres -d repo_search_feedback_issue162 -c 'CREATE ROLE repo_search_journal_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE; GRANT repo_search_journal_writer TO repo_search_journal_runtime WITH INHERIT FALSE, SET TRUE;'
port=$(docker port "$cid" 5432/tcp | cut -d: -f2)
runner=("$stage/venv/bin/python" -B)
if [[ "${RS_MEASURE_COVERAGE:-0}" = 1 ]]; then
  : "${COVERAGE_RCFILE:?coverage config required}"
  coverage_pin=$(grep '^coverage==' qa/crap/requirements.txt)
  uv pip install --python "$stage/venv/bin/python" --no-deps "$coverage_pin"
  runner+=(-m coverage run)
fi
RS_TEST_DSN="host=127.0.0.1 port=$port dbname=repo_search_feedback_issue162 user=repo_search_journal_writer" PYTHONPATH="$root/gateway:$root/research/portable-journal" "${runner[@]}" -m unittest discover -s research/portable-journal -p 'test_*.py' -v
docker exec "$cid" psql -X -U postgres -d repo_search_feedback_issue162 -Atc "SELECT 'requests',count(*) FROM repo_search_journal.requests UNION ALL SELECT 'feedback',count(*) FROM repo_search_journal.feedback;"
# Docker --rm removal can lag stop or report an already removed container.
# Require a successful inventory read and bounded observed absence.
docker stop --time 5 "$cid" >/dev/null 2>&1 || true
for _ in $(seq 1 10); do
  remaining=$(docker ps -a --filter id="$cid" --format '{{.ID}}')
  if [[ -z "$remaining" ]]; then
    cid=""
    break
  fi
  sleep 1
done
[[ -z "$cid" ]]
echo PORTABLE_JOURNAL_FIXTURE_PASS_AND_REMOVED
