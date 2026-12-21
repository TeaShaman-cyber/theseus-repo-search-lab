import json
import subprocess
import tempfile
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from scripts.git_source_reference import rehydrate_git_sources
from theseus_repo_search.artifact import SCHEMA, _json_line
from theseus_repo_search.model import ArtifactManifest, ArtifactScope, ProducerPin
from theseus_repo_search.sources import scan_lean_sources


class GitSourceReferenceTests(unittest.TestCase):
    def test_fresh_git_checkout_regenerates_exact_source_member(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            repo = root / "upstream"
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo/"A.lean").write_text("@[inline] def skipped := 1\ntheorem a : True := by trivial\n")
            (repo/"Public.lean").write_text("public theorem fresh : True := by trivial\n")
            (repo/"tests").mkdir()
            (repo/"tests/B.lean").write_text("theorem b : True := by trivial\n")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=QA", "-c",
                            "user.email=qa@example.invalid", "commit", "-qm", "fixture"], check=True)
            commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
            data = b"".join(_json_line(c.to_dict()) for c in scan_lean_sources(
                repo, source_commit=commit, tracked_only=True, exclude_prefixes=("tests/",)))
            manifest = ArtifactManifest(
                SCHEMA, "example/repo", commit, "",
                ProducerPin("lean-dep-viz", "example/tool", "a"*40, "b"*64),
                ArtifactScope(("A",), "internal_only", ("tests/",)),
                "c"*64, "d"*64, sha256(data).hexdigest(), 1, 0, True, "e"*64)
            descriptor = root/"descriptor.json"
            descriptor.write_text(json.dumps({
                "schema":"theseus.lean-git-source.v2", "source_id":"example",
                "source_repo":"example/repo","source_commit":commit,"source_subdir":"",
                "root_modules":["A"],"build_target":"A","exclude_source_prefixes":["tests/"]}))
            def local_checkout(_url, revision, dest, **kwargs):
                # This fixture deliberately uses a local repository, not the
                # production GitHub checkout transport.
                subprocess.run(["git", "clone", "--quiet", "--no-checkout", "--",
                                str(repo), str(dest)], check=True)
                subprocess.run(["git", "-C", str(dest), "checkout", "--quiet",
                                "--detach", revision], check=True)
            with patch("scripts.git_source_reference.checkout_exact", side_effect=local_checkout):
                self.assertEqual(rehydrate_git_sources(manifest, descriptor), data)
                # Legacy v1 omitted the attributed declaration. The remaining
                # theorem's exact original source bytes are still authoritative.
                chunks = scan_lean_sources(repo, source_commit=commit, tracked_only=True,
                                           exclude_prefixes=("tests/",))
                self.assertEqual([c.declaration_hint for c in chunks], ["skipped", "a", "fresh"])
                before_public = b"".join(_json_line(c.to_dict()) for c in chunks[:2])
                historical = replace(manifest, sources_sha256=sha256(before_public).hexdigest())
                self.assertEqual(rehydrate_git_sources(historical, descriptor), before_public)
                legacy = _json_line(chunks[1].to_dict())
                legacy_manifest = replace(manifest, sources_sha256=sha256(legacy).hexdigest())
                self.assertEqual(rehydrate_git_sources(legacy_manifest, descriptor), legacy)
                with self.assertRaisesRegex(ValueError, "hash mismatch"):
                    rehydrate_git_sources(replace(manifest, sources_sha256="0"*64), descriptor)
            payload = json.loads(descriptor.read_text())
            payload["source_commit"] = "f"*40
            descriptor.write_text(json.dumps(payload))
            with patch("scripts.git_source_reference.checkout_exact") as checkout:
                with self.assertRaisesRegex(ValueError, "differs"):
                    rehydrate_git_sources(manifest, descriptor)
                checkout.assert_not_called()
