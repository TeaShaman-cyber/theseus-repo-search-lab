"""The measurement worker accepts a catalog source, not a filesystem path."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from measure import child, locate

from theseus_repo_search.accepted_catalog import load_accepted_catalog


class WorkerInputTests(unittest.TestCase):
    def test_arbitrary_path_is_not_a_source(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "receipt.json").write_text("{}")
            with patch("measure.verify_split_projection") as verify:
                with self.assertRaisesRegex(ValueError, "accepted corpus"):
                    child(str(root))
                verify.assert_not_called()

    def test_receipt_outside_cache_rejected(self):
        item = next(i for i in load_accepted_catalog(
            Path("producer/accepted-corpora.json")).corpora
            if i.source_id == "bignum-memory")
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            outside = home / "outside"
            outside.mkdir()
            (outside / "receipt.json").write_text("{}")
            artifact = home / ".cache/theseus-repo-search/split-v1" / item.artifact_identity
            artifact.mkdir(parents=True)
            (artifact / "redirect").symlink_to(outside, target_is_directory=True)
            with patch("measure.Path.home", return_value=home), self.assertRaisesRegex(
                ValueError, "outside canonical cache"
            ):
                locate(item.source_id)



if __name__ == "__main__":
    unittest.main()
