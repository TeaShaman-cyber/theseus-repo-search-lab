"""Exercise real package recovery and split/CSV preparation, without a provider."""
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from prepare_accepted import prepare_candidate

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256, corpus_payload
from theseus_repo_search.intake_candidate import SCHEMA
from theseus_repo_search.projection import build_projection
from theseus_repo_search.split_projection import (
    build_split_projection,
    split_projection_sha256,
)


class PrepareCandidateTests(unittest.TestCase):
    def test_exact_package_and_split_prepare_without_activating_candidate(self):
        from tests.test_multicorpus import MultiCorpusCacheTests

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            catalog, repo, _, _, assets, fake_gh, count = MultiCorpusCacheTests()._fixture(root)
            full = root / 'reference.sqlite'
            fingerprint = build_projection(root / 'artifact', full)
            split = build_split_projection(full, root / 'reference-split', fingerprint)
            item = replace(catalog.corpora[0], split_projection_sha256=split_projection_sha256(split))
            previous = replace(item, artifact_identity='a'*64, split_projection_sha256='b'*64,
                               release_tag=f'accepted-artifact/{item.source_id}/'+ 'a'*16)
            active = replace(catalog, corpora=(previous,))
            path = repo / 'producer/accepted-corpora.json'
            path.write_text(json.dumps({'schema': active.schema, 'release_repository': active.release_repository,
                                        'corpora': [corpus_payload(previous)]}))
            before = path.read_bytes()
            registry = repo / 'producer/intake-candidates'
            registry.mkdir()
            candidate_path = registry / (item.source_id + '.json')
            payload = {'schema': SCHEMA, 'base_catalog_sha256': accepted_catalog_sha256(active),
                       'replaces_artifact_identity': previous.artifact_identity,
                       'shard_id': '01', 'corpus': corpus_payload(item)}
            candidate_path.write_text(json.dumps(payload))
            work = root / 'work'
            work.mkdir()
            with patch.dict(os.environ, {'FAKE_GH_ASSETS': str(assets), 'FAKE_GH_COUNT': str(count)}):
                candidate = prepare_candidate(repo, work, item.source_id, gh_executable=str(fake_gh))
            self.assertEqual(candidate.item, item)
            report = json.loads((work / 'stage/manifest.json').read_text())
            self.assertEqual(report['artifact_identity'], item.artifact_identity)
            self.assertEqual(report['split_pin'], item.split_projection_sha256)
            self.assertGreater(report['documents'], 0)
            self.assertTrue((work / 'baseline.json').is_file())
            self.assertEqual(path.read_bytes(), before)
            from materialize import stage_manifest

            from scripts.materialize_kusto_graph import load_prepared_candidate_graph
            from theseus_repo_search.pg_generation import generation_id
            revision = "f"*40
            manifest = stage_manifest(work / "stage", item)
            controls = len(json.loads((work / "baseline.json").read_text())["controls"])
            receipt = {"revision": revision, "manifest": manifest,
                       "catalog_sha256": accepted_catalog_sha256(candidate.catalog),
                       "release_tag": item.release_tag, "generation_id": generation_id(manifest),
                       "controls": controls}
            (work / "receipt.json").write_text(json.dumps(receipt))
            summary = {"status": "PREPARED_NOT_ACTIVE", "revision": revision,
                       "base_catalog_sha256": candidate.base_catalog_sha256,
                       "candidate_catalog_sha256": receipt["catalog_sha256"],
                       "source_id": item.source_id, "artifact_identity": item.artifact_identity,
                       "generation_id": receipt["generation_id"], "split_pin": item.split_projection_sha256,
                       "nodes": split["nodes"], "edges": split["edges"],
                       "sources": split["sources"], "controls": controls}
            (work / "candidate-summary.json").write_text(json.dumps(summary))
            observed, nodes, edges, meta, provenance = load_prepared_candidate_graph(repo, work, item.source_id, revision)
            self.assertEqual(observed, item)
            self.assertEqual(len(nodes), split["nodes"])
            self.assertEqual(len(edges), split["edges"])
            self.assertEqual(meta["artifact_identity"], item.artifact_identity)
            self.assertTrue(provenance.created_from_authoritative_source)
            # The operator must select the exact registered generation before
            # contacting a provider. Preserve the ordinary accepted SQLite path.
            import contextlib
            import io

            from scripts import materialize_kusto_graph as kusto

            for args in (
                ["--source", item.source_id, "--candidate-stage", str(work), "--prepare-revision", revision],
                ["--source", item.source_id, "--catalog", str(root / "prospective.json"),
                 "--db", str(full), "--fingerprint", fingerprint],
            ):
                (root / "prospective.json").write_text(json.dumps({
                    "schema": candidate.catalog.schema, "release_repository": candidate.catalog.release_repository,
                    "corpora": [corpus_payload(c) for c in candidate.catalog.corpora]}))
                with (patch.object(kusto, "__file__", str(repo / "scripts/materialize_kusto_graph.py")),
                      patch("sys.argv", ["materialize_kusto_graph.py", *args]),
                      patch.dict(os.environ, {"REPO_SEARCH_KUSTO_CLUSTER": "fixture",
                                             "REPO_SEARCH_KUSTO_DATABASE": "fixture"}),
                      patch.object(kusto, "KustoClient", side_effect=RuntimeError("provider boundary")) as connect,
                      self.assertRaisesRegex(RuntimeError, "provider boundary")):
                    kusto.main()
                connect.assert_called_once_with("fixture", "fixture")
            for args in (
                ["--source", item.source_id, "--candidate-stage", str(work)],
                ["--source", item.source_id, "--db", str(full)],
            ):
                with (patch("sys.argv", ["materialize_kusto_graph.py", *args]),
                      contextlib.redirect_stderr(io.StringIO()), patch.object(kusto, "KustoClient") as connect,
                      self.assertRaises(SystemExit)):
                    kusto.main()
                connect.assert_not_called()
            for filename, changed in (
                ("receipt.json", []),
                ("receipt.json", {**receipt, "generation_id": "0"*64}),
                ("receipt.json", {**receipt, "release_tag": "wrong"}),
                ("receipt.json", {**receipt, "catalog_sha256": "0"*64}),
                ("receipt.json", {**receipt, "controls": 0}),
                ("candidate-summary.json", {**summary, "status": "ACTIVE"}),
            ):
                target = work / filename
                original = target.read_bytes()
                target.write_text(json.dumps(changed))
                with self.subTest(filename=filename, changed=changed), self.assertRaises((ValueError, TypeError)):
                    load_prepared_candidate_graph(repo, work, item.source_id, revision)
                target.write_bytes(original)
            with self.assertRaises(ValueError):
                load_prepared_candidate_graph(repo, work, item.source_id, "bad")
            with self.assertRaises(ValueError):
                kusto.read_graph_files(work, {**split, "nodes": split["nodes"] + 1})
            with self.assertRaises(ValueError):
                load_prepared_candidate_graph(repo, work, item.source_id, "0"*40)
            edge_path = work / "split/edges.csv"
            edge_path.write_bytes(edge_path.read_bytes() + b"bad")
            with self.assertRaises(ValueError):
                load_prepared_candidate_graph(repo, work, item.source_id, revision)
            self.assertEqual(path.read_bytes(), before)
            bad = root / 'bad'
            bad.mkdir()
            payload['corpus']['split_projection_sha256'] = '0'*64
            candidate_path.write_text(json.dumps(payload))
            with (patch.dict(os.environ, {'FAKE_GH_ASSETS': str(assets), 'FAKE_GH_COUNT': str(count)}),
                  self.assertRaisesRegex(ValueError, 'logical split')):
                prepare_candidate(repo, bad, item.source_id, gh_executable=str(fake_gh))
            self.assertFalse((bad / 'stage').exists())
            self.assertEqual(path.read_bytes(), before)
