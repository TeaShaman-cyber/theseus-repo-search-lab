import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_retrieval

from theseus_repo_search.graph import dependencies, path, reverse_dependencies
from theseus_repo_search.retrieval import context
from theseus_repo_search.turso_query import ReadConnection, query_graph


class TursoGraphTests(unittest.TestCase):
    def test_cli_partial_path_is_degraded_with_artifact_identity(self):
        from theseus_repo_search import cli
        from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
        from theseus_repo_search.graph import GraphResult

        item = AcceptedCorpus('zeta', 'tag', 'asset', 'receipt', 'descriptor', 'a'*64, 'b'*64)
        catalog = AcceptedCatalog('theseus.repo-search.accepted-catalog.v1', 'example/repo', (item,))
        args = cli.build_parser().parse_args([
            'turso-graph', '--catalog', 'catalog.json', '--organization', 'example',
            '--source-id', 'zeta', '--operation', 'path', '--name', 'A', '--target', 'B',
        ])
        result = GraphResult('path:A->B', (), ('Pkg',), 'internal_only', False, 'git', 'commit', None, True, False)
        with patch.object(cli, 'load_accepted_catalog', return_value=catalog), patch.object(cli, 'connect_corpus'), patch.object(cli, 'query_graph', return_value=result), patch.object(cli, '_emit') as emit:
            self.assertEqual(args.func(args), 0)
        payload = emit.call_args.args[0]
        self.assertEqual(payload['status'], 'DEGRADED')
        self.assertFalse(payload['found'])
        self.assertEqual(payload['artifact_identity'], item.artifact_identity)
        self.assertEqual(payload['source_revision'], 'commit')

    def test_graph_payload_reports_connection_backend(self):
        from theseus_repo_search import cli
        from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
        from theseus_repo_search.graph import GraphResult

        item = AcceptedCorpus("zeta", "tag", "asset", "receipt", "descriptor", "a"*64, "b"*64,
                              split_projection_sha256="c"*64)
        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "example/repo", (item,))
        result = GraphResult("deps:A", (), ("Pkg",), "internal_only", True, "git", "commit", None, True, False)
        connection = type("LayerbaseConnection", (), {"graph_backend": "layerbase"})()

        payload = cli._turso_graph_payload(result, connection, item, catalog)

        self.assertEqual(payload["graph_backend"], "layerbase")
        self.assertEqual(payload["split_projection_sha256"], item.split_projection_sha256)

        local = cli._turso_graph_payload(result, object(), item, catalog)
        self.assertEqual(local["graph_backend"], "local-duckdb")
        self.assertEqual(local["split_projection_sha256"], item.split_projection_sha256)

    def test_hosted_graph_and_context_reuse_existing_results(self):
        with tempfile.TemporaryDirectory() as d:
            db, _ = test_retrieval.RetrievalTests().build_db(Path(d))
            start, end = 'Zeta23.Tiny.lemmaR_tight_two', 'Zeta23.Tiny.N0star_lower_moment'
            client = Mock()
            with sqlite3.connect(db) as local:
                client.query_rows.side_effect = lambda _host, _token, sql, args=(): local.execute(sql, args).fetchall()
                conn = ReadConnection(client, 'db.example', 'read-token')
                self.assertEqual(query_graph(conn, 'deps', start, depth=1), dependencies(db, start))
                self.assertEqual(query_graph(conn, 'rdeps', end, depth=1), reverse_dependencies(db, end))
                self.assertEqual(query_graph(conn, 'path', start, target=end, depth=1), path(db, start, end, max_depth=1))
                self.assertEqual(query_graph(conn, 'context', start, depth=1), context(db, start, depth=1))

    def test_budget_exhaustion_is_not_a_complete_graph_or_no_path(self):
        with tempfile.TemporaryDirectory() as d:
            db, _ = test_retrieval.RetrievalTests().build_db(Path(d))
            start, end = 'lean:Zeta23.Tiny.lemmaR_tight_two', 'lean:Zeta23.Tiny.N0star_lower_moment'
            with sqlite3.connect(db) as local:
                local.execute('INSERT INTO edges VALUES (?,?,?,?,?)', (start,start,'type_dependency','ELABORATED_TYPE_DEPENDENCY','test'))
                client = Mock()
                client.query_rows.side_effect = lambda _host, _token, sql, args=(): local.execute(sql, args).fetchall()
                conn = ReadConnection(client,'db.example','read-token')
                result = query_graph(conn,'deps',start,depth=1,max_edges=1)
                self.assertFalse(result.complete_within_scope)
                self.assertEqual(len(result.edges),1)
                result = query_graph(conn,'path',start,target=end,depth=1,max_edges=1)
                self.assertFalse(result.complete_within_scope)
                self.assertFalse(result.found)
                result = query_graph(conn,'context',start,depth=1,max_edges=1)
                self.assertFalse(result['complete_within_scope'])

    def test_explicit_root_only_budget_recovers_long_source_without_expanding_graph(self):
        from hashlib import sha256

        from theseus_repo_search.errors import RepoSearchError

        with tempfile.TemporaryDirectory() as d:
            db, original = test_retrieval.RetrievalTests().build_db(Path(d))
            name = 'Zeta23.Tiny.lemmaR_tight_two'
            long_text = original + "x" * 20000
            with sqlite3.connect(db) as local:
                local.execute("UPDATE sources SET text=?,content_sha256=? WHERE declaration_hint=?",
                              (long_text, sha256(long_text.encode()).hexdigest(), 'lemmaR_tight_two'))
                client = Mock()
                client.query_rows.side_effect = lambda _h, _t, sql, args=(): local.execute(sql,args).fetchall()
                conn = ReadConnection(client,'db.example','read-token')
                ordinary = query_graph(conn,'context',name,depth=0,token_budget=4000)
                self.assertEqual(ordinary['status'],'DEGRADED')
                self.assertEqual(ordinary['chunks'],[])
                self.assertEqual(ordinary['omitted_chunks'][0]['reason'],'TOKEN_BUDGET')
                extended = query_graph(conn,'context',name,depth=0,token_budget=6000)
                self.assertEqual(extended['status'],'FOUND')
                self.assertEqual(extended['chunks'][0]['text'],long_text)
                self.assertEqual(extended['graph_edges'],[])
                for depth,budget in ((1,6000),(0,8193),(0,True),(0,6000.5)):
                    with self.subTest(depth=depth,budget=budget),self.assertRaises(RepoSearchError):
                        query_graph(conn,'context',name,depth=depth,token_budget=budget)

    def test_accepted_cli_context_lazy_reviewed_links(self):
        from theseus_repo_search import cli
        from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus

        root = Path(__file__).resolve().parents[1]
        # Freeze the reviewed generation independently of future catalog refreshes.
        item = AcceptedCorpus(
            "openai-matrix-exponent", "fixture", "fixture.tar.gz", "receipt.json", "descriptor.json",
            "db43e3627eeb6d8ffb1c2a1b8db69c46eea2cc354994d2205429d3259e5f78b0", "f" * 64,
            split_projection_sha256="6c848a462e1d9d26ba440ce44e0ad062e9a1470d90e907a1811fee10dcd591ea",
        )
        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "example/repo", (item,))
        args = cli.build_parser().parse_args([
            "turso-graph", "--catalog", str(root / "producer/accepted-corpora.json"),
            "--organization", "example", "--source-id", item.source_id,
            "--operation", "context", "--name", "Tagged.cancel",
        ])
        with (
            patch.object(cli, "ensure_serving_graph", return_value=Path("fixture.duckdb")),
            patch.object(cli.SplitGraphConnection, "__enter__"),
            patch.object(cli.SplitGraphConnection, "__exit__", return_value=False),
            patch.object(cli, "_turso_client"),
            patch.object(cli, "connect_corpus"),
            patch.object(cli, "query_graph", return_value={}) as query,
            patch.object(cli, "_turso_graph_payload", return_value={}),
        ):
            cli._turso_graph_query_payload(args, catalog=catalog)
        loader = query.call_args.kwargs.get("source_links_loader")
        self.assertIsNotNone(loader)
        self.assertIsNone(loader(frozenset({"lean:unreviewed"})))
        links = loader(frozenset({"lean:OAI.LinearAlgebra.MatrixExponent.Wire.bit"}))
        self.assertEqual(links.artifact_identity, item.artifact_identity)
        self.assertEqual(len(links.links), 1)
