"""Exercise the actual PostgreSQL coverage shell block with inert commands."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


class PostgresCoverageGateTests(unittest.TestCase):
    def test_failed_stage_stops_coverage_and_later_commands(self):
        source = Path(__file__).with_name('run.sh').read_text()
        start = source.index('if [ "${RS_POSTGRES_MEASURE:-0}" = 1 ]; then')
        end = source.index('\nfi\n', start) + len('\nfi\n')
        block = source[start:end]
        shell = '''set -eu
out=$FIXTURE_DIR
prepared_token=fixture
EXPECTED_SHA=fixture
 git() { printf '%s\\n' fixture; }
 uv() { printf '%s\\n' install >> "$out/calls"; [ "$FAIL_STAGE" != install ]; }
''' + block + '\nprintf "%s\\n" combined >> "$out/calls"\n'
        stages = ['install', 'profile', 'scorer', 'native', 'candidate', 'canary']
        for failure in [*stages, 'none']:
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                executable = root / 'gateway-venv/bin/python'
                executable.parent.mkdir(parents=True)
                executable.write_text('''#!/bin/sh
case "$*" in
  *test_workbench_reader_profile.py*) stage=profile ;;
  *test_runtime_scorer_pushdown.py*) stage=scorer ;;
  *test_native_fts_reader.py*) stage=native ;;
  *test_prepare_candidate.py*) stage=candidate ;;
  *generation_canary.py*) stage=canary ;;
  *) exit 99 ;;
esac
printf '%s\\n' "$stage" >> "$FIXTURE_DIR/calls"
[ "$FAIL_STAGE" != "$stage" ]
''')
                executable.chmod(0o700)
                result = subprocess.run(['sh', '-c', shell], env={**os.environ, 'FIXTURE_DIR': directory,
                                        'RS_POSTGRES_MEASURE': '1', 'FAIL_STAGE': failure},
                                        capture_output=True, text=True, timeout=5, check=False)
                expected = [*stages, 'combined'] if failure == 'none' else stages[:stages.index(failure)+1]
                self.assertEqual((root / 'calls').read_text().splitlines(), expected)
                self.assertEqual(result.returncode, 0 if failure == 'none' else 1)
