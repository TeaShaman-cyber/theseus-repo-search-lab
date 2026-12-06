"""Reviewed hosted link policy, without provider IO."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from reviewed_source_links import reviewed_source_links
from runtime_federation import request_federation

from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError

ROOT = Path(__file__).resolve().parents[2]
# Historical acceptance controls must not prevent a future catalog refresh.
# These exact artifact and split identities are from the actual-provider receipt.
GENERATIONS = (
    ("mathlib-order",
     "53a4fd233b552f7c3236efb4e7e597ba59d0fd9ab95762f057b6444ce89b4042",
     "60dd568bc052ed201bdeb3a208844160e9ced5e6567ed1d4504111638689d7d7"),
    ("veil",
     "81071f68ec2fbf1eb31f86ce5b01b7e6b19fa2fd0808da49c67044842b6812b5",
     "d00b26843b7745fea116a3a788e249989b74ab8489ddaf6d896b8954ab1b3b82"),
    ("clrs-lean",
     "330a626b36463b97354271588e49dbbae28659b8e48e410f74a8a621e1f44034",
     "7f3b99a1843a3dea7104df5e47724458d5259ddf4ed609718d3b165071ac6933"),
)
CATALOG = AcceptedCatalog(
    "theseus.repo-search.accepted-catalog.v1",
    "example/repo",
    tuple(
        AcceptedCorpus(
            sid, "fixture", "fixture.zip", "receipt.json", "descriptor.json",
            artifact, "f" * 64, split_projection_sha256=split_pin,
        )
        for sid, artifact, split_pin in GENERATIONS
    ),
)


class ReviewedSourceLinksTests(unittest.TestCase):
    def item(self, source_id):
        return next(item for item in CATALOG.corpora if item.source_id == source_id)

    def test_exact_reviewed_corpus_bytes(self):
        for sid, count in (("mathlib-order", 5), ("veil", 1), ("clrs-lean", 3)):
            with self.subTest(source_id=sid):
                item = self.item(sid)
                links = reviewed_source_links(item)
                self.assertEqual(links.artifact_identity, item.artifact_identity)
                self.assertEqual(len(links.links), count)
                self.assertEqual(
                    (Path(__file__).parent / "reviewed-links" / (sid + ".json")).read_bytes(),
                    (ROOT / "producer/pilots/generated-source-links" / (sid + ".json")).read_bytes(),
                )

    def test_stale_identity_and_unreviewed_source_do_not_open_sidecar(self):
        item = self.item("veil")
        for changed in (
            replace(item, artifact_identity="a" * 64),
            replace(item, split_projection_sha256="b" * 64),
            replace(item, source_id="unreviewed"),
        ):
            with self.subTest(item=changed), patch("reviewed_source_links.load_source_links") as load:
                self.assertIsNone(reviewed_source_links(changed))
                load.assert_not_called()

    def test_matching_sidecar_corruption_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "veil.json").write_text("{}")
            with (
                patch("reviewed_source_links.LINK_ROOT", directory),
                self.assertRaisesRegex(RepoSearchError, "trusted pin"),
            ):
                reviewed_source_links(self.item("veil"))

    def test_only_layerbase_runtime_installs_reviewed_policy(self):
        with (
            patch("runtime_federation.load_catalog", return_value=CATALOG),
            patch("runtime_federation.layerbase_connection", return_value=Mock()),
            patch("runtime_federation.request_graph_client"),
        ):
            fed = request_federation(None, {"REPO_SEARCH_GRAPH_BACKEND": "layerbase"}, ())
        self.assertEqual(len(fed.source_link_reader(self.item("veil")).links), 1)
