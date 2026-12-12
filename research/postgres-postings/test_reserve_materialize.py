"""Local reserve loader invariants independent of a live DB."""
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from reserve_materialize import (
    DATABASE_LIMIT,
    DISK_HEADROOM,
    check_disk,
    validate_stage,
)

from theseus_repo_search.accepted_catalog import (
    accepted_catalog_sha256,
    load_accepted_catalog,
)
from theseus_repo_search.pg_generation import generation_id

ROOT = Path(__file__).resolve().parents[2]
CATALOG = load_accepted_catalog(ROOT / "producer/accepted-corpora.json")
ITEM = next(i for i in CATALOG.corpora if i.source_id == "openai-euler")
REVISION = "a"*40
MANIFEST = {"source_id": ITEM.source_id, "artifact_identity": ITEM.artifact_identity,
            "files": {"nodes.csv": {"bytes": 1024}}}
BASELINE = {"controls": [{}]}
RECEIPT = {"revision": REVISION, "catalog_sha256": accepted_catalog_sha256(CATALOG),
           "release_tag": ITEM.release_tag, "manifest": MANIFEST,
           "generation_id": generation_id(MANIFEST), "controls": 1}


class ReserveLoaderTests(unittest.TestCase):
    def test_candidate_selection_is_explicit_and_never_rewrites_active(self):
        import json
        import tempfile
        from dataclasses import replace

        from reserve_materialize import select_load_catalog

        from theseus_repo_search.accepted_catalog import corpus_payload
        from theseus_repo_search.intake_candidate import load_intake_candidate

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            registry = root / "producer/intake-candidates"
            registry.mkdir(parents=True)
            path = root / "producer/accepted-corpora.json"
            before = (ROOT / "producer/accepted-corpora.json").read_bytes()
            path.write_bytes(before)
            source = ITEM.source_id
            replacement = replace(ITEM, artifact_identity="d"*64, split_projection_sha256="e"*64,
                                  release_tag=f"accepted-artifact/{source}/" + "d"*16)
            payload = {"schema": "theseus.repo-search.intake-candidate.v1",
                       "base_catalog_sha256": accepted_catalog_sha256(CATALOG),
                       "replaces_artifact_identity": ITEM.artifact_identity, "shard_id": "01",
                       "corpus": corpus_payload(replacement)}
            entry = registry / (source + ".json")
            entry.write_text(json.dumps(payload))
            candidate = load_intake_candidate(root, source)
            active, old = select_load_catalog(root, source)
            prospective, new = select_load_catalog(root, source, candidate=True)
            self.assertEqual(active, CATALOG)
            self.assertNotEqual(old.artifact_identity, new.artifact_identity)
            self.assertEqual(prospective, candidate.catalog)
            self.assertEqual(new, candidate.item)
            self.assertEqual(path.read_bytes(), before)
            with self.assertRaises(ValueError):
                select_load_catalog(root, "unregistered", candidate=True)
            entry.write_text(json.dumps({**payload, "shard_id": "02"}))
            with self.assertRaises(ValueError):
                select_load_catalog(root, source, candidate=True)

    def test_exact_stage_receipt(self):
        with patch("reserve_materialize.stage_manifest", return_value=MANIFEST):
            self.assertEqual(validate_stage(CATALOG, ITEM, Path("stage"), BASELINE, RECEIPT, REVISION),
                             generation_id(MANIFEST))

    def test_reject_wrong_receipt(self):
        for changed in ({"revision": "b"*40}, {"catalog_sha256": "0"*64},
                        {"release_tag": "wrong"}, {"manifest": {}},
                        {"generation_id": "0"*64}, {"controls": 0}):
            with self.subTest(changed=changed), patch("reserve_materialize.stage_manifest", return_value=MANIFEST), self.assertRaises(ValueError):
                validate_stage(CATALOG, ITEM, Path("stage"), BASELINE, {**RECEIPT, **changed}, REVISION)

    def test_headroom_is_required_before_loading(self):
        with patch("reserve_materialize.shutil.disk_usage", return_value=Mock(free=DISK_HEADROOM+4095)), self.assertRaises(ValueError):
            check_disk(Path("."), MANIFEST)
        with patch("reserve_materialize.shutil.disk_usage", return_value=Mock(free=DISK_HEADROOM+4096)):
            check_disk(Path("."), MANIFEST)
        self.assertEqual(DATABASE_LIMIT, 16*1024**3)


class LocalReadbackTests(unittest.TestCase):
    def test_explicit_local_copy_keeps_scorer_and_never_uses_remote_digest(self):
        from materialize import verify_data

        conn, stage = Mock(), Mock()
        with (patch("materialize.verify_local_rows", return_value={"postings": 2}) as local,
              patch("materialize.verify_blocks") as remote,
              patch("materialize._search_controls", return_value={"controls": 1}) as scorer):
            self.assertEqual(verify_data(conn, stage, "fixture", {}, compact=True, local_copy=True),
                             ({"postings": 2}, {"controls": 1}))
        local.assert_called_once_with(conn, stage, "fixture", compact=True)
        remote.assert_not_called()
        scorer.assert_called_once()

    def test_local_copy_mismatch_fails_before_scorer(self):
        from materialize import GenerationValidationError, verify_data

        with (patch("materialize.verify_local_rows", side_effect=ValueError("row mismatch")),
              patch("materialize.verify_blocks") as remote,
              patch("materialize._search_controls") as scorer,
              self.assertRaises(GenerationValidationError)):
            verify_data(Mock(), Mock(), "fixture", {}, local_copy=True)
        remote.assert_not_called()
        scorer.assert_not_called()
