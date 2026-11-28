"""Native Lake path response contract (#248)."""
import json
import tempfile
import unittest
from pathlib import Path

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.lake_module_paths import read_lake_module_paths


class LakeModulePathTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.paths = ("proof/maintheorem/CountedRoute/Main.lean", "Solution.lean")
        for path in self.paths:
            f = self.root / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("theorem witness : True := True.intro\n")
        self.modules = ("CountedRoute.Main", "Solution")

    def read(self, paths, modules=None, tracked=None):
        return read_lake_module_paths(
            "\n".join(json.dumps(str(p)) for p in paths),
            modules=self.modules if modules is None else modules,
            source_root=self.root,
            tracked_paths=set(self.paths) if tracked is None else tracked,
        )

    def test_preserves_exact_relative_paths(self):
        self.assertEqual(self.read([self.root / self.paths[0], self.paths[1]]),
                         dict(zip(self.modules, self.paths, strict=True)))

    def test_rejects_missing_extra_or_duplicate_result(self):
        for paths in (self.paths[:1], (*self.paths, self.paths[1]), (self.paths[0], self.paths[0])):
            with self.subTest(paths=paths), self.assertRaises(RepoSearchError):
                self.read(paths)

    def test_rejects_swapped_modules_and_untracked_path(self):
        with self.assertRaises(RepoSearchError):
            self.read(self.paths[::-1])
        with self.assertRaises(RepoSearchError):
            self.read(self.paths, tracked={self.paths[1]})

    def test_rejects_escape_and_symlink(self):
        for path in ("../Main.lean", "proof/../Solution.lean"):
            with self.subTest(path=path), self.assertRaises(RepoSearchError):
                self.read([path, self.paths[1]])
        link = self.root / "link"
        link.symlink_to(self.root / "proof", target_is_directory=True)
        path = "link/maintheorem/CountedRoute/Main.lean"
        with self.assertRaises(RepoSearchError):
            self.read([path, self.paths[1]], tracked={path, self.paths[1]})

    def test_rejects_duplicate_module_and_invalid_json(self):
        with self.assertRaises(RepoSearchError):
            self.read(self.paths, modules=("Solution", "Solution"))
        with self.assertRaises(RepoSearchError):
            read_lake_module_paths("null\n[]", modules=self.modules,
                                   source_root=self.root, tracked_paths=set(self.paths))
