import unittest
from dataclasses import replace

from theseus_repo_search.accepted_catalog import AcceptedCorpus
from theseus_repo_search.split_intake import motherduck_targets
from theseus_repo_search.split_turso import split_database_name, split_projection_sha256


class SplitSelectionTests(unittest.TestCase):
    def setUp(self):
        self.split = {"profile":"repo-search-split-v1","artifact_identity":"a"*64,
                      "full_projection_fingerprint":"b"*64,"search_projection_fingerprint":"c"*64,
                      "nodes":3,"edges":2,"sources":4}
        self.item = AcceptedCorpus("fixture","tag","asset","receipt","descriptor","a"*64,"d"*64,
                                   split_projection_sha256=split_projection_sha256(self.split))
        self.evidence = {"split":self.split,
                         "search":{"status":"CREATED","database":split_database_name(self.item),"database_id":"provider-id",
                                   "artifact_identity":self.item.artifact_identity,
                                   "split_projection_sha256":self.item.split_projection_sha256},
                         "graph":{"status":"CREATED","tables":list(motherduck_targets(self.item,"my_db")),
                                  "nodes":3,"edges":2}}
        self.report = {"graph_nodes":3,"graph_edges":2}

    def test_postgres_layerbase_evidence_binds_generation_and_graph(self):
        from hashlib import sha256

        from scripts.check_corpus_selection import validate_postgres_split_evidence
        from theseus_repo_search.pg_generation import TABLES, generation_id

        item = self.item
        manifest = {"profile": "repo-search-postings-generation-v1",
                    "source_id": item.source_id, "artifact_identity": item.artifact_identity,
                    "split_pin": item.split_projection_sha256, "layout_sha256": "f"*64,
                    "files": {name+".csv": {"sha256": "e"*64, "bytes": 8} for name in TABLES}}
        identity = generation_id(manifest)
        prefix = "rs_split_" + sha256(f"{item.source_id}:{item.artifact_identity}:{item.split_projection_sha256}".encode()).hexdigest()[:32] + "_"
        search = {"status": "VERIFIED", "backend": "postgres", "generation_id": identity,
                  "manifest": manifest, "readback_profile": "ordered-local-copy-v1",
                  "rows": {"nodes": 3, "sources": 4, "lengths": 4, "postings": 7, "meta": 9},
                  "search": {"controls": 4, "max_abs_error": 0.0}}
        graph = {"status": "VERIFIED", "backend": "layerbase", "parity": "PASS",
                 "artifact_identity": item.artifact_identity, "split_projection_sha256": item.split_projection_sha256,
                 "tables": [prefix+x for x in ("nodes", "edges", "meta")], "nodes": 3, "edges": 2}
        evidence = {"split": self.split, "search": search, "graph": graph}
        route = {"source_id": item.source_id, "artifact_identity": item.artifact_identity,
                 "split_pin": item.split_projection_sha256, "generation_id": identity, "shard_id": "shard-01"}
        self.assertEqual(validate_postgres_split_evidence(evidence, item, self.report, route), identity)
        for bad in (
            None, {},
            {**evidence, "split": {**self.split, "edges": 9}},
            {**evidence, "search": {**search, "manifest": {**manifest, "artifact_identity": "0"*64}}},
            {**evidence, "search": {**search, "manifest": {**manifest, "files": {}}}},
            {**evidence, "search": {**search, "manifest": {**manifest, "files": {**manifest["files"], "nodes.csv": {"sha256": "bad", "bytes": -1}}}}},
            {**evidence, "search": {**search, "generation_id": "0"*64}},
            {**evidence, "search": {**search, "rows": {**search["rows"], "sources": 9}}},
            {**evidence, "search": {**search, "search": {"controls": 0, "max_abs_error": 0}}},
            {**evidence, "graph": {**graph, "backend": "motherduck"}},
            {**evidence, "graph": {**graph, "tables": ["wrong", *graph["tables"][1:]]}},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_postgres_split_evidence(bad, item, self.report, route)
        with self.assertRaises(ValueError):
            validate_postgres_split_evidence(evidence, item, self.report, {**route, "generation_id": "0"*64})

    def test_v2_selection_reconstructs_exact_postgres_stage_and_checks_live_generation(self):
        import json
        import runpy
        import tempfile
        from dataclasses import asdict
        from hashlib import sha256
        from pathlib import Path

        from scripts.check_corpus_selection import (
            POSTGRES_SCHEMA,
            capture_live,
            selected_gce_route,
            verify_selection,
        )
        from tests.test_intake_coverage_replay import (
            IntakeCoverageReplayTests,
            build_fixture,
        )
        from theseus_repo_search.accepted_catalog import (
            AcceptedCatalog,
            accepted_catalog_sha256,
            corpus_payload,
        )
        from theseus_repo_search.artifact import artifact_identity, load_artifact
        from theseus_repo_search.pg_generation import build_manifest, generation_id
        from theseus_repo_search.projection import projection_fingerprint
        from theseus_repo_search.retrieval import context
        from theseus_repo_search.split_projection import build_split_projection

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifact, db = build_fixture(root)
            manifest, _, _, _ = load_artifact(artifact)
            split = build_split_projection(db, root / "split", projection_fingerprint(db))
            item = replace(self.item, source_descriptor="producer/sources/fixture.json", artifact_identity=artifact_identity(manifest),
                           split_projection_sha256=split_projection_sha256(split))
            catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1","owner/repo",(item,))
            path = root / "catalog.json"
            path.write_text(json.dumps({**asdict(catalog), "corpora": [corpus_payload(item)]}))
            code = Path("research/postgres-postings")
            stage = root / "stage"
            runpy.run_path(str(code / "export.py"))["_export_verified"](item, root / "split", stage, split)
            layout = sha256((code/"schema.sql").read_bytes()+b"\0"+(code/"finish.sql").read_bytes()).hexdigest()
            pg = build_manifest(stage, source_id=item.source_id, artifact_identity=item.artifact_identity,
                                split_pin=item.split_projection_sha256, layout_sha256=layout)
            identity = generation_id(pg)
            route = {"source_id": item.source_id, "artifact_identity": item.artifact_identity,
                     "split_pin": item.split_projection_sha256, "generation_id": identity, "shard_id": "shard-01",
                     "authority": {"kind": manifest.source_authority.kind, **asdict(manifest.source_authority)}}
            doc = {"schema": "theseus.repo-search.gce-catalog-routes.v1", "routes": [route]}
            self.assertEqual(selected_gce_route(catalog, item, doc), route)
            with self.assertRaises(ValueError):
                selected_gce_route(catalog, item, {**doc, "routes": []})
            evidence = {"split": split,
                        "search": {"status": "VERIFIED", "backend": "postgres", "generation_id": identity,
                                   "manifest": pg, "readback_profile": "ordered-local-copy-v1",
                                   "rows": {"nodes": split["nodes"], "sources": split["sources"],
                                            "lengths": split["sources"], "postings": 7, "meta": 9},
                                   "search": {"controls": 4, "max_abs_error": 0.0}},
                        "graph": {"status": "VERIFIED", "backend": "layerbase", "parity": "PASS",
                                  "artifact_identity": item.artifact_identity, "split_projection_sha256": item.split_projection_sha256,
                                  "tables": [n.rsplit(".",1)[-1] for n in motherduck_targets(item,"repo_search_graphs")],
                                  "nodes": split["nodes"], "edges": split["edges"]}}
            plan = IntakeCoverageReplayTests().plan()
            w = plan["witnesses"][0]
            target = "lean:"+w["declaration"]
            bound = {"source_id": item.source_id, "artifact_identity": item.artifact_identity,
                     "catalog_sha256": accepted_catalog_sha256(catalog), "source_revision": manifest.source_revision,
                     "generation_id": identity}

            def run(args):
                if "graph-search" in args:
                    return {**bound, "backend": "postgres+kusto", "lexical_status": "FOUND", "graph_status": "FOUND",
                            "searched_corpora": 1, "unavailable_corpora": 0, "graph_unavailable": [],
                            "hits": [{**bound, "declaration_id": target, "source_path": w["source_path"], "text": "source"}],
                            "graphs": [{**bound, "backend": "kusto", "root": target, "found": True, "status": "FOUND",
                                        "projection_nodes": split["nodes"], "projection_edges": split["edges"],
                                        "direction": "forward", "depth": 1, "producer_kind": manifest.producer.kind,
                                        "nodes": [{"id": "lean:"+w["neighbor"], "depth": 1}]}]}
                return {**context(db, target, depth=1), **bound, "graph_backend": "layerbase",
                        "lexical_backend": "postgres", "split_projection_sha256": item.split_projection_sha256}

            receipt = capture_live(path, item, plan, split_evidence=evidence, schema=POSTGRES_SCHEMA, runner=run)
            self.assertEqual(verify_selection(item, catalog, receipt, artifact, route=route)["graph_edges"], 1)
            captured = receipt["witnesses"][0]["context"]
            self.assertNotIn("text", captured["chunks"][0])
            with self.assertRaisesRegex(ValueError, "unsupported coverage receipt schema"):
                capture_live(path, item, plan, split_evidence=evidence, schema="unknown", runner=run)
            with self.assertRaisesRegex(ValueError, "unsupported coverage receipt schema"):
                verify_selection(item, catalog, {**receipt, "schema": "unknown"}, artifact, route=route)
            captured["lexical_backend"] = "turso"
            with self.assertRaisesRegex(ValueError, "did not use PostgreSQL"):
                verify_selection(item, catalog, receipt, artifact, route=route)
            captured["lexical_backend"] = "postgres"
            # Exercise the actual record-live CLI and ensure invalid evidence is
            # never written. The query fixture provides only observed fields.
            from unittest.mock import patch

            from scripts import check_corpus_selection as selection
            plan_path, evidence_path, routes_path = (root / n for n in ("plan.json", "evidence.json", "routes.json"))
            for file, value in ((plan_path, plan), (evidence_path, evidence), (routes_path, doc)):
                file.write_text(json.dumps(value))
            output = root / "coverage.json"
            args = ["check_corpus_selection.py", "record-live", "--catalog", str(path),
                    "--source-id", item.source_id, "--plan", str(plan_path), "--out", str(output),
                    "--split-evidence", str(evidence_path), "--postgres"]
            with (patch("sys.argv", args), patch.object(selection, "GCE_ROUTES", routes_path),
                  patch.object(selection, "run_json", side_effect=run)):
                selection.main()
            self.assertEqual(json.loads(output.read_text())["schema"], POSTGRES_SCHEMA)

            captured["generation_id"] = "0"*64
            with self.assertRaisesRegex(ValueError, "generation mismatch"):
                verify_selection(item, catalog, receipt, artifact, route=route)
            captured["generation_id"] = identity
            with self.assertRaisesRegex(ValueError, "source authority"):
                verify_selection(item, catalog, receipt, artifact, route={**route, "authority": {}})
            # Coherent but invented generation pin cannot pass offline exact export.
            pg["files"]["postings.csv"]["sha256"] = "0"*64
            wrong = generation_id(pg)
            evidence["search"]["generation_id"] = wrong
            route["generation_id"] = wrong
            for result in receipt["witnesses"][0].values():
                result["generation_id"] = wrong
            with self.assertRaisesRegex(ValueError, "reconstructed stage"):
                verify_selection(item, catalog, receipt, artifact, route=route)

    def test_exact_split_evidence_required_and_target_identity_checked(self):
        from scripts.check_corpus_selection import validate_split_evidence

        validate_split_evidence(self.evidence,self.item,self.report)
        for bad in (None,{**self.evidence,"split":{**self.split,"edges":9}},
                    {**self.evidence,"search":{**self.evidence["search"],"database":"old-full"}},
                    {**self.evidence,"graph":{**self.evidence["graph"],"edges":1}},
                    {**self.evidence,"graph":{**self.evidence["graph"],"tables":["my_db.main.wrong"]}}):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                validate_split_evidence(bad,self.item,self.report)

    def test_legacy_entry_cannot_carry_split_evidence(self):
        from scripts.check_corpus_selection import validate_split_evidence

        with self.assertRaises(ValueError):
            validate_split_evidence(self.evidence,replace(self.item,split_projection_sha256=None),self.report)

    def test_context_requires_local_split_route(self):
        from scripts.check_corpus_selection import validate_context

        w={"declaration":"M.a","source_path":"M.lean"}
        c={"source_id":"fixture","artifact_identity":"a"*64,"status":"FOUND","target_id":"lean:M.a",
           "chunks":[{"declaration_id":"lean:M.a","source_path":"M.lean"}]}
        with self.assertRaisesRegex(ValueError,"local"):
            validate_context(c,w,self.item)
        validate_context({**c,"graph_backend":"local-duckdb","split_projection_sha256":self.item.split_projection_sha256},w,self.item)

    def test_materializer_receipt_and_missing_provider_identity(self):
        from scripts.check_corpus_selection import (
            normalize_split_evidence,
            validate_split_evidence,
        )
        evidence = {**self.evidence,"search":{**self.evidence["search"],"database_id":"provider-id"}}
        wrapped = {"status":"READY","local":{"split":evidence["split"]},"search":evidence["search"],"graph":evidence["graph"]}
        self.assertEqual(normalize_split_evidence(wrapped),evidence)
        validate_split_evidence(evidence,self.item,self.report)
        for missing in (None,""," "):
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                validate_split_evidence({**evidence,"search":{**evidence["search"],"database_id":missing}},self.item,self.report)
        with self.assertRaises(ValueError):
            normalize_split_evidence({**wrapped,"status":"RECONCILIATION_REQUIRED"})

    def test_catalog_sync_routes_split_without_full_upload(self):
        from pathlib import Path
        from unittest.mock import Mock, patch

        from theseus_repo_search import cli
        from theseus_repo_search.accepted_catalog import AcceptedCatalog
        catalog=AcceptedCatalog("theseus.repo-search.accepted-catalog.v1","owner/repo",(self.item,))
        args=cli.build_parser().parse_args(["sync-turso-catalog","--catalog","catalog.json","--cache-dir","cache","--organization","example","--group","repo-search","--duckdb","/custom/duckdb"])
        with (
            patch.object(cli,"load_accepted_catalog",return_value=catalog),
            patch.object(cli,"prepare_catalog_graph",return_value={"directory":"/cache/split","split":{"full_projection_fingerprint":"b"*64}}) as prepare,
            patch.object(cli,"_turso_client",return_value=Mock()),
            patch.object(cli,"TursoMaterializer") as full,
            patch.object(cli,"materialize_split_search",return_value={"status":"REUSED","database_id":"provider-id"}) as split,
            patch.object(cli,"_emit") as emit,
        ):
            self.assertEqual(cli._cmd_sync_turso_catalog(args),0)
        full.return_value.materialize.assert_not_called()
        self.assertEqual(prepare.call_args.kwargs["executable"],"/custom/duckdb")
        self.assertEqual(split.call_args.args[:3],(self.item,Path("/cache/split"),"b"*64))
        self.assertEqual(emit.call_args.args[0]["synced_corpora"],1)
