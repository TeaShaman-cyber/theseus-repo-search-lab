"""Local installer lifecycle with an isolated, cheap fake package installer."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SpecdInstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = dict(os.environ, HOME=str(self.root), CI='', SPECD_CACHE_ROOT=str(self.root / 'cache'))
        bin_dir = self.root / 'bin'
        bin_dir.mkdir()
        for name, contents in {'node': '#!/bin/sh\nif [ "$1" = -e ] && [ "${FAIL_NATIVE:-}" = 1 ]; then exit 98; fi\necho fake-node-abi\n', 'npm': '#!/bin/sh\nif [ "$1" = -v ]; then echo 11; exit; fi\nexit 97\n'}.items():
            path = bin_dir / name
            path.write_text(contents)
            path.chmod(0o755)
        self.env['PATH'] = str(bin_dir) + os.pathsep + self.env['PATH']

    def project(self, name, lock='same'):
        p = self.root / name
        p.mkdir()
        shutil.copy2(ROOT / 'tools/specd/install', p / 'install')
        runner = ROOT / 'tools/specd/run'
        if runner.exists():
            shutil.copy2(runner, p / 'run')
        (p / 'package.json').write_text('{}')
        (p / 'package-lock.json').write_text(lock)
        recipe = p / 'install-local'
        recipe.write_text('#!/bin/sh\nset -eu\ncd "$(dirname "$0")"\n[ "${FAIL_INSTALL:-}" != 1 ]\nmkdir -p node_modules/.bin\nprintf "#!/bin/sh\\necho 0.2.0\\n" > node_modules/.bin/specd\nchmod +x node_modules/.bin/specd\n')
        recipe.chmod(0o755)
        return p

    def invoke(self, p, **env):
        return subprocess.run([str(p / 'install')], env=dict(self.env, **env), capture_output=True, text=True, check=False)

    def test_two_fresh_worktrees_share_one_install(self):
        a, b = self.project('a'), self.project('b')
        for p in (a, b):
            result = self.invoke(p)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((p / 'node_modules').is_symlink())
        self.assertEqual((a / 'node_modules').resolve(), (b / 'node_modules').resolve())
        self.assertEqual(len(list((self.root / 'cache').glob('*/node_modules'))), 1)

    def test_lock_change_gets_separate_cache(self):
        a, b = self.project('a'), self.project('b', 'different')
        for p in (a, b):
            result = self.invoke(p)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotEqual((a / 'node_modules').resolve(), (b / 'node_modules').resolve())

    def test_failed_cold_install_never_publishes(self):
        p = self.project('a')
        self.assertNotEqual(self.invoke(p, FAIL_INSTALL='1').returncode, 0)
        self.assertFalse((p / 'node_modules').exists())
        self.assertFalse(list((self.root / 'cache').glob('*/node_modules')))

    def test_ci_stays_local(self):
        p = self.project('ci')
        result = self.invoke(p, CI='true')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((p / 'node_modules').is_dir())
        self.assertFalse((p / 'node_modules').is_symlink())

    def test_warm_reuse_does_not_run_recipe(self):
        a, b = self.project('a'), self.project('b')
        self.assertEqual(self.invoke(a).returncode, 0)
        self.assertEqual(self.invoke(b, FAIL_INSTALL='1').returncode, 0)
        self.assertEqual((a / 'node_modules').resolve(), (b / 'node_modules').resolve())

    def test_native_failure_never_publishes(self):
        p = self.project('a')
        self.assertNotEqual(self.invoke(p, FAIL_NATIVE='1').returncode, 0)
        self.assertFalse((p / 'node_modules').exists())
        self.assertFalse(list((self.root / 'cache').glob('*/node_modules')))

    def test_concurrent_fresh_worktrees_share_one_install(self):
        a, b = self.project('a'), self.project('b')
        processes = [subprocess.Popen([str(p / 'install')], env=self.env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE) for p in (a, b)]
        for process in processes:
            _, errors = process.communicate(timeout=10)
            self.assertEqual(process.returncode, 0, errors.decode())
        self.assertEqual((a / 'node_modules').resolve(), (b / 'node_modules').resolve())
        self.assertEqual(len(list((self.root / 'cache').glob('*/node_modules'))), 1)

    def test_foreign_link_not_replaced_or_installed(self):
        p = self.project('a')
        foreign = self.root / 'foreign'
        foreign.mkdir()
        (p / 'node_modules').symlink_to(foreign)
        self.assertNotEqual(self.invoke(p).returncode, 0)
        self.assertEqual((p / 'node_modules').resolve(), foreign)
        self.assertFalse(list((self.root / 'cache').glob('*/node_modules')))

    def managed(self, p):
        shared = self.root / '.local/opt/theseus-shared-tools/specd'
        shared.mkdir(parents=True)
        for name in ('package.json', 'package-lock.json', 'install-local'):
            shutil.copy2(p / name, shared / name)
        subprocess.run([str(shared / 'install-local')], check=True, env=self.env)
        launcher = self.root / 'bin/theseus-run'
        launcher.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$HOME/managed-calls"\nexec "$@"\n')
        launcher.chmod(0o755)
        return shared

    def test_managed_install_reuses_shared_without_local_link(self):
        p = self.project('a')
        self.managed(p)
        result = self.invoke(p, SPECD_CACHE_ROOT='', FAIL_INSTALL='1')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((p / 'node_modules').exists())
        self.assertFalse((self.root / '.cache/theseus-specd').exists())
        calls = (self.root / 'managed-calls').read_text().splitlines()
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0].endswith('/node_modules/.bin/specd --version'))
        self.assertTrue(calls[1].startswith('node -e '))

    def test_managed_pin_drift_fails_without_installing(self):
        p = self.project('a')
        shared = self.managed(p)
        (shared / 'package-lock.json').write_text('drift')
        result = self.invoke(p, SPECD_CACHE_ROOT='')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((p / 'node_modules').exists())
        self.assertIn('pin mismatch', result.stderr)

    def test_managed_run_ignores_stale_project_link(self):
        p = self.project('a')
        self.managed(p)
        (p / 'node_modules').symlink_to(self.root / 'missing')
        runner = p / 'run'
        self.assertTrue(runner.is_file(), 'missing managed QA entrypoint')
        result = subprocess.run([str(runner), '--version'],
                                env=dict(self.env, SPECD_CACHE_ROOT=''),
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '0.2.0')
        calls = (self.root / 'managed-calls').read_text().splitlines()
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].endswith('/node_modules/.bin/specd --version'))
        self.assertTrue((p / 'node_modules').is_symlink())

    def test_managed_native_failure_does_not_install_fallback(self):
        p = self.project('a')
        self.managed(p)
        result = self.invoke(p, SPECD_CACHE_ROOT='', FAIL_NATIVE='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((p / 'node_modules').exists())
        self.assertFalse((self.root / '.cache/theseus-specd').exists())

    def test_ci_does_not_use_managed_launcher(self):
        p = self.project('a')
        self.managed(p)
        result = self.invoke(p, SPECD_CACHE_ROOT='', CI='true')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / 'managed-calls').exists())
        self.assertTrue((p / 'node_modules').is_dir())
        self.assertFalse((p / 'node_modules').is_symlink())
