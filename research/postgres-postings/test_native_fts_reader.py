"""Contract tests for the opt-in PostgreSQL native reader."""
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from theseus_repo_search.errors import RepoSearchError

IDENTITY = "a"*64
ROW = (7,"src:a","rev","A.lean",1,2,"A","body",3.0)


class NativeReaderTests(unittest.TestCase):
    def test_native_lexical_read_keeps_source_identity_and_score_direction(self):
        from pg_reader.native_fts import native_ranked_hydrated

        conn = Mock()
        conn.execute.side_effect = [Mock(fetchone=Mock(return_value=(True,))),
                                    Mock(fetchall=Mock(return_value=[ROW]))]
        self.assertEqual(native_ranked_hydrated(conn, IDENTITY, ["Nat","Prime"], "AND", 5),
                         [(*ROW[1:-1],-3.0)])
        self.assertEqual(conn.execute.call_args.args[1], ('"Nat" & "Prime"',5))

    def test_missing_or_wrong_index_is_not_empty_success(self):
        from pg_reader.native_fts import native_ranked_hydrated

        for value in (None,(False,)):
            conn = Mock()
            conn.execute.return_value.fetchone.return_value = value
            with self.assertRaises(RepoSearchError) as caught:
                native_ranked_hydrated(conn, IDENTITY, ["theorem"], "OR", 5)
            self.assertEqual(caught.exception.code,"BLOCKED_PROJECTION_INTEGRITY")
            self.assertEqual(conn.execute.call_count,1)

    def test_invalid_native_rows_fail_closed(self):
        from pg_reader.native_fts import native_ranked_hydrated

        for rows in ([ROW,ROW],[(*ROW[:-1],float("nan"))],
                     [(*ROW[:-1],-1.0)],[(None,*ROW[1:])], [(7,None,*ROW[2:])],
                     [(*ROW[:-1],1.0),(8,*ROW[1:-1],2.0)],
                     [(i,*ROW[1:]) for i in range(6)]):
            conn = Mock()
            conn.execute.side_effect = [Mock(fetchone=Mock(return_value=(True,))),
                                        Mock(fetchall=Mock(return_value=rows))]
            with self.assertRaises(RepoSearchError):
                native_ranked_hydrated(conn, IDENTITY, ["theorem"], "OR", 5)

    def test_reader_selects_native_only_when_explicit(self):
        from pg_reader.reader import search_generation

        conn = Mock()
        rows = [ROW[1:]]
        def lexical_control(_lookup, _query, **kwargs):
            return kwargs["lexical_reader"](["theorem"],"OR",1)
        with (patch("pg_reader.reader.open_generation",return_value=nullcontext((Mock(),Mock()))),
              patch("pg_reader.reader.search_connection",side_effect=lexical_control),
              patch("pg_reader.reader.native_ranked_hydrated",return_value=rows) as native):
            self.assertEqual(search_generation(conn,Mock(),IDENTITY,"theorem",limit=1,native_fts=True),rows)
            native.assert_called_once_with(conn,IDENTITY,["theorem"],"OR",1)


    def test_build_uses_same_readiness_contract(self):
        from physical_indexes import ensure_native_index

        conn = Mock()
        conn.execute.return_value.fetchone.side_effect = [(True,),("repo_search_owner",)]
        ensure_native_index(conn, IDENTITY)
        self.assertIn("CREATE INDEX",str(conn.execute.call_args_list[0].args[0]))
        self.assertEqual(conn.execute.call_count,6)

    def test_native_query_rejects_non_word_tokens(self):
        from pg_reader.native_fts import native_query

        for terms,op,count in ((["a b"],"AND",5), (["a"],"OTHER",5),
                               (["a"],"AND",51), (["a"],"AND",True), ([], "OR",5)):
            with self.assertRaises(ValueError):
                native_query(terms,op,count)

    def test_empty_is_success_only_after_readiness_check(self):
        from pg_reader.native_fts import native_ranked_hydrated

        conn = Mock()
        conn.execute.side_effect = [Mock(fetchone=Mock(return_value=(True,))),
                                    Mock(fetchall=Mock(return_value=[]))]
        self.assertEqual(native_ranked_hydrated(conn,IDENTITY,["α"],"OR",5),[])
        self.assertEqual(conn.execute.call_args.args[1], ('"α"',5))

    def test_native_read_uses_scoped_interface_without_index_argument(self):
        from pg_reader.native_fts import native_ranked_hydrated

        conn = Mock()
        conn.execute.side_effect = [Mock(fetchone=Mock(return_value=(True,))),
                                    Mock(fetchall=Mock(return_value=[ROW]))]
        native_ranked_hydrated(conn,IDENTITY,["Nat","Prime"],"AND",5)
        statement,params = conn.execute.call_args.args
        self.assertIn("rs_native_search_v1",str(statement))
        self.assertNotIn("fts_search(",str(statement))
        self.assertEqual(params,('"Nat" & "Prime"',5))

    def test_extension_bootstrap_checks_existing_roles_and_acl(self):
        from physical_indexes import prepare_native_extension

        conn = Mock()
        conn.execute.return_value.fetchone.side_effect = [(True,),None,(True,),(True,)]
        prepare_native_extension(conn)
        statements = [str(c.args[0]) for c in conn.execute.call_args_list]
        self.assertIn("CREATE SCHEMA rs_native_fts",statements)
        self.assertIn("REVOKE ALL ON SCHEMA rs_native_fts FROM PUBLIC",statements)
        self.assertFalse(any("GRANT" in x and "TO repo_search_reader" in x for x in statements))
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = (False,)
        with self.assertRaises(ValueError):
            prepare_native_extension(conn)
        self.assertEqual(conn.execute.call_count,1)

    def test_scoped_function_rejects_nonowner_installation(self):
        from physical_indexes import ensure_native_search

        conn = Mock()
        conn.execute.return_value.fetchone.return_value = ("postgres",)
        with self.assertRaises(ValueError):
            ensure_native_search(conn,"unused")
        self.assertEqual(conn.execute.call_count,1)

    def test_native_build_budget_preserves_ordinary_index_budget(self):
        from physical_indexes import configure_index_build

        for native, timeout in ((False,"90s"),(True,"900s")):
            conn = Mock()
            configure_index_build(conn,native_fts=native)
            calls = [c.args for c in conn.execute.call_args_list]
            self.assertIn(("SELECT set_config('statement_timeout', %s, true)",(timeout,)),calls)
            self.assertIn(("SET LOCAL lock_timeout = '2s'",),calls)
            self.assertIn(("SET LOCAL maintenance_work_mem = '32MB'",),calls)
            self.assertIn(("SET LOCAL max_parallel_maintenance_workers = 0",),calls)
