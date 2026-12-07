"""Reviewed hosted link policy, without provider IO."""
import tempfile
import unittest
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from federation_tools import Federation
from runtime_federation import request_federation

from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.reviewed_source_links import (
    LINKED_NODE_IDS,
    reviewed_source_links,
)

ROOT = Path(__file__).resolve().parents[2]
# Historical acceptance controls must not prevent a future catalog refresh.
# These exact artifact and split identities are from the actual-provider receipt.
GENERATIONS = (
    ("openai-matrix-exponent",
     "db43e3627eeb6d8ffb1c2a1b8db69c46eea2cc354994d2205429d3259e5f78b0",
     "6c848a462e1d9d26ba440ce44e0ad062e9a1470d90e907a1811fee10dcd591ea"),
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
        for sid, count in (("mathlib-order", 5), ("veil", 1), ("clrs-lean", 3), ("openai-matrix-exponent", 1)):
            with self.subTest(source_id=sid):
                item = self.item(sid)
                expected_nodes = LINKED_NODE_IDS[sid]
                links = reviewed_source_links(item, expected_nodes)
                self.assertEqual(links.artifact_identity, item.artifact_identity)
                self.assertEqual(len(links.links), count)
                self.assertEqual({link.node_id for link in links.links}, expected_nodes)
                self.assertEqual(
                    (ROOT / "src/theseus_repo_search/reviewed-links" / (sid + ".json")).read_bytes(),
                    (ROOT / "producer/pilots/generated-source-links" / (sid + ".json")).read_bytes(),
                )

    def test_stale_identity_and_unreviewed_source_do_not_open_sidecar(self):
        item = self.item("veil")
        for changed in (
            replace(item, artifact_identity="a" * 64),
            replace(item, split_projection_sha256="b" * 64),
            replace(item, source_id="unreviewed"),
        ):
            with self.subTest(item=changed), patch("theseus_repo_search.reviewed_source_links.load_source_links") as load:
                self.assertIsNone(reviewed_source_links(changed, LINKED_NODE_IDS["veil"]))
                load.assert_not_called()

    def test_matching_sidecar_corruption_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "veil.json").write_text("{}")
            with (
                patch("theseus_repo_search.reviewed_source_links.LINK_ROOT", directory),
                self.assertRaisesRegex(RepoSearchError, "integrity validation") as captured,
            ):
                reviewed_source_links(self.item("veil"), LINKED_NODE_IDS["veil"])
            self.assertNotIn(str(directory), str(captured.exception))

    def test_missing_or_unreadable_sidecar_falls_back_to_ordinary_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "veil.json").mkdir()  # open() fails with IsADirectoryError
            with (
                patch("theseus_repo_search.reviewed_source_links.LINK_ROOT", directory),
                self.assertLogs("theseus_repo_search.reviewed_source_links", level="WARNING") as captured,
            ):
                self.assertIsNone(reviewed_source_links(self.item("veil"), LINKED_NODE_IDS["veil"]))
            self.assertIn("using ordinary context", captured.output[0])
            self.assertNotIn(str(directory), captured.output[0])

    def test_unlisted_missing_declaration_does_not_open_corrupt_reviewed_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "veil.json").write_text("{")
            with patch("theseus_repo_search.reviewed_source_links.LINK_ROOT", directory):
                self.assertIsNone(
                    reviewed_source_links(
                        self.item("veil"), frozenset({"lean:Veil.unreviewed"})
                    )
                )

    def test_changed_identity_at_federation_uses_ordinary_degraded_context(self):
        original = self.item("veil")
        changed = replace(original, artifact_identity="a" * 64)
        catalog = AcceptedCatalog(CATALOG.schema, CATALOG.release_repository, (changed,))
        service = Federation(catalog, Mock(), source_link_reader=reviewed_source_links)

        @contextmanager
        def connection(_item):
            yield Mock()

        service._open_connection = connection
        baseline = {
            "status": "DEGRADED",
            "missing_source": [{"declaration_id": "lean:Veil.generated", "distance": 1}],
            "chunks": [],
            "omitted_chunks": [],
            "graph_edges": [],
            "estimated_tokens": 0,
        }
        with (
            patch("federation_tools.query_graph", return_value=baseline) as query,
            patch("federation_tools._turso_graph_payload", side_effect=lambda result, *_: result),
            patch("theseus_repo_search.reviewed_source_links.load_source_links") as load,
        ):
            observed = service.context(changed.source_id, "lean:Veil.root")
        self.assertEqual(observed, baseline)
        self.assertIsNone(query.call_args.kwargs["source_links"])
        loader = query.call_args.kwargs["source_links_loader"]
        self.assertIsNone(loader(LINKED_NODE_IDS["veil"]))
        load.assert_not_called()

    def test_federation_defers_missing_exact_generation_sidecar_to_lazy_reader(self):
        item = self.item("veil")
        service = Federation(
            AcceptedCatalog(CATALOG.schema, CATALOG.release_repository, (item,)),
            Mock(),
            source_link_reader=reviewed_source_links,
        )

        @contextmanager
        def connection(_item):
            yield Mock()

        service._open_connection = connection
        baseline = {
            "status": "DEGRADED",
            "missing_source": [{"declaration_id": "lean:Veil.generated", "distance": 1}],
            "chunks": [],
            "omitted_chunks": [],
            "graph_edges": [],
            "estimated_tokens": 0,
        }
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with (
                patch("theseus_repo_search.reviewed_source_links.LINK_ROOT", directory),
                patch("federation_tools.query_graph", return_value=baseline) as query,
                patch("federation_tools._turso_graph_payload", side_effect=lambda result, *_: result),
            ):
                observed = service.context(item.source_id, "lean:Veil.root")
                loader = query.call_args.kwargs["source_links_loader"]
                self.assertIsNone(query.call_args.kwargs["source_links"])
                self.assertIsNotNone(loader)
                with self.assertLogs("theseus_repo_search.reviewed_source_links", level="WARNING") as captured:
                    self.assertIsNone(loader(LINKED_NODE_IDS["veil"]))
        self.assertEqual(observed, baseline)
        self.assertIn("using ordinary context", captured.output[0])
        self.assertNotIn(tmp, captured.output[0])

    def test_only_layerbase_runtime_installs_reviewed_policy(self):
        with (
            patch("runtime_federation.load_catalog", return_value=CATALOG),
            patch("runtime_federation.layerbase_connection", return_value=Mock()),
            patch("runtime_federation.request_graph_client"),
        ):
            fed = request_federation(None, {"REPO_SEARCH_GRAPH_BACKEND": "layerbase"}, ())
        self.assertEqual(
            len(fed.source_link_reader(self.item("veil"), LINKED_NODE_IDS["veil"]).links), 1
        )

    def test_non_layerbase_runtime_does_not_install_reviewed_policy(self):
        base = Federation(CATALOG, Mock())
        with patch("runtime_federation.request_graph_client"):
            fed = request_federation(base, {"REPO_SEARCH_GRAPH_BACKEND": "turso"}, ())
        self.assertIsNone(fed.source_link_reader)
