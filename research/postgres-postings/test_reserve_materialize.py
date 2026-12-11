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
