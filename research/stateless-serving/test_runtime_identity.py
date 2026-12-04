import subprocess
import tempfile
import unittest
from pathlib import Path

from runtime_identity import copy_runtime_code, source_identity, verify_prepared_code


class RuntimeIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'source'
        self.root.mkdir()
        self.runtime = Path(tmp.name) / 'runtime'
        self.runtime.mkdir()
        self.git('init', '-q')
        for name in ('src/module.py', 'scripts/tool.py', 'research/stateless-serving/replay.py'):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('value = 1\n')
        self.git('add', '.')
        self.commit()

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.root), *args], text=True)

    def commit(self):
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture')

    def prepare(self):
        identity = source_identity(self.root)
        copy_runtime_code(self.root, self.runtime, identity)
        return identity

    def test_exact_prepared_code_accepts_and_excludes_untracked_files(self):
        (self.root / 'src/ignored.py').write_text('untracked\n')
        identity = self.prepare()
        self.assertFalse((self.runtime / 'src/ignored.py').exists())
        self.assertEqual(verify_prepared_code(self.root, self.runtime, identity), identity['revision'])

    def test_previous_revision_is_rejected_even_with_identical_code(self):
        identity = self.prepare()
        (self.root / 'README.md').write_text('new revision\n')
        self.git('add', '.')
        self.commit()
        with self.assertRaisesRegex(ValueError, 'revision'):
            verify_prepared_code(self.root, self.runtime, identity)

    def test_modified_or_extra_prepared_code_is_rejected(self):
        identity = self.prepare()
        path = self.runtime / 'src/module.py'
        path.write_text('value = 2\n')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            verify_prepared_code(self.root, self.runtime, identity)
        path.write_text('value = 1\n')
        (self.runtime / 'canary/extra.py').write_text('extra\n')
        with self.assertRaisesRegex(ValueError, 'inventory'):
            verify_prepared_code(self.root, self.runtime, identity)

    def test_dirty_source_is_rejected(self):
        (self.root / 'src/module.py').write_text('value = 2\n')
        with self.assertRaisesRegex(ValueError, 'clean'):
            source_identity(self.root)

    def test_missing_legacy_or_forged_receipt_is_rejected(self):
        identity = self.prepare()
        for receipt in (None, {"revision": identity["revision"], "files": {}}):
            with self.subTest(receipt=receipt), self.assertRaises(ValueError):
                verify_prepared_code(self.root, self.runtime, receipt)
        (self.runtime / 'scripts/tool.py').unlink()
        with self.assertRaisesRegex(ValueError, 'inventory'):
            verify_prepared_code(self.root, self.runtime, identity)

    def test_missing_runtime_directory_is_rejected(self):
        identity = self.prepare()
        (self.runtime / "scripts/tool.py").unlink()
        (self.runtime / "scripts").rmdir()
        with self.assertRaisesRegex(ValueError, "missing directory"):
            verify_prepared_code(self.root, self.runtime, identity)

    def test_runtime_symlink_is_rejected(self):
        identity = self.prepare()
        original = self.runtime / "src/module.py"
        original.unlink()
        original.symlink_to(self.root / "src/module.py")
        with self.assertRaisesRegex(ValueError, "contains symlink"):
            verify_prepared_code(self.root, self.runtime, identity)
