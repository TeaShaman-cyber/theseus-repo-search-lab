"""Private scratch controls; actual legacy cache verifier always retained."""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from pathlib import Path

from probe import locate, sha

from theseus_repo_search import multicorpus
from theseus_repo_search.errors import RepoSearchError


def main():
    db, split, corpus = locate("bignum-memory")
    original = db.parent
    receipt = json.loads((original / "verified.json").read_text())
    repo = Path.cwd()
    before = sha(db)
    with tempfile.TemporaryDirectory(prefix="rs425-cold-control-") as td:
        root = Path(td)
        stage = root / "stage"
        stage.mkdir()
        (stage / "release").mkdir()
        shutil.copytree(original / "release" / "artifact", stage / "release" / "artifact")
        shutil.copyfile(db, stage / "index.sqlite")
        shutil.copyfile(original / "verified.json", stage / "verified.json")
        # Private copies of the actual producer inputs, preserving relative paths.
        repo_copy = root / "repo"
        descriptor = repo_copy / corpus.source_descriptor
        runner = repo_copy / (corpus.runner_config or "producer/runner.json")
        for path in (descriptor, runner):
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(repo / path.relative_to(repo_copy), path)

        def verify(path):
            return multicorpus._verify_cached_state(
                path, corpus=corpus, repository_root=repo_copy,
                cache_identity=receipt["catalog_sha256"], legacy=True)

        def tree_hashes(path):
            return {str(p.relative_to(path)): sha(p) for p in path.rglob("*") if p.is_file()}

        def rejects(path, expected):
            try:
                verify(path)
            except (ValueError, RepoSearchError) as exc:
                assert expected in str(exc), str(exc)
            else:
                raise AssertionError("existing full verification accepted changed data")

        assert verify(stage).projection_fingerprint == split["full_projection_fingerprint"]
        tree = tree_hashes(stage)
        final = root / "final"
        stage.rename(final)
        assert tree_hashes(final) == tree
        assert verify(final).projection_fingerprint == split["full_projection_fingerprint"]
        # File tree unchanged, current descriptor changed.
        contents = descriptor.read_bytes()
        descriptor.write_bytes(contents + b"\n")
        assert tree_hashes(final) == tree
        rejects(final, "source descriptor differs")
        descriptor.write_bytes(contents)
        assert verify(final).projection_fingerprint == split["full_projection_fingerprint"]
        # DB alone unchanged does not attest the artifact.
        nodes = final / "release" / "artifact" / "nodes.jsonl"
        contents = nodes.read_bytes()
        nodes.write_bytes(contents + b"\n")
        assert sha(final / "index.sqlite") == tree["index.sqlite"]
        assert tree_hashes(final) != tree
        rejects(final, "hash mismatch for nodes.jsonl")
        nodes.write_bytes(contents)
        assert tree_hashes(final) == tree
        # Same bytes at a different directory are not the original inode.
        other = root / "other"
        shutil.copytree(final, other)
        assert tree_hashes(other) == tree
        assert (other / "index.sqlite").stat().st_ino != (final / "index.sqlite").stat().st_ino
        assert verify(other).projection_fingerprint == split["full_projection_fingerprint"]
        # Normal transaction on the private DB changes bytes and full fingerprint.
        with sqlite3.connect(final / "index.sqlite") as conn:
            conn.execute("UPDATE nodes SET name=name||'_changed' WHERE id=(SELECT min(id) FROM nodes)")
        assert sha(final / "index.sqlite") != tree["index.sqlite"]
        rejects(final, "cached projection fingerprint mismatch")
    assert sha(db) == before
    print(json.dumps({"same_tree_rename": True, "descriptor_change_rejected_despite_same_tree": True,
                      "artifact_change_rejected_despite_same_db": True,
                      "independent_copy_equal_bytes_distinct_inode": True,
                      "normal_db_change_rejected": True, "source_unchanged": True,
                      "scratch_removed": True}, indent=2))


if __name__ == "__main__":
    main()
