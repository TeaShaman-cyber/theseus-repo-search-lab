"""Runtime scorer must bound remote postings without changing canonical scorer.sql."""
import os
import unittest

from pg_reader.reader import _ranked_statement, _runtime_terms


class RuntimeScorerPushdownTests(unittest.TestCase):
    def test_local_phrase_checks_use_physical_index_without_changing_remote_sql(self):
        from unittest.mock import Mock

        from pg_reader.reader import ranked_hydrated

        conn = Mock()
        conn.execute.return_value.fetchall.return_value = []
        self.assertEqual(ranked_hydrated(conn, [["t", "real", "cos"]], "OR", 5,
                                         indexed_phrase=True), [])
        statement = conn.execute.call_args.args[0].as_string()
        self.assertIn("FROM postings next", statement)
        self.assertIn("FROM postings WHERE term = ANY(%s::text[])", statement)
        self.assertIn("FROM candidate_postings next", _ranked_statement())
        self.assertIn("FROM postings next", _ranked_statement(indexed_phrase=True))

    @unittest.skipUnless(os.environ.get("RS_LOCAL_COPY_FIXTURE") == "1", "disposable PostgreSQL required")
    def test_indexed_phrase_matches_existing_ranker_on_postgres(self):
        import psycopg
        from pg_reader.reader import ranked_hydrated

        with psycopg.connect(host="127.0.0.1", port=os.environ["PGPORT"],
                             dbname="repo_search_ci", user="postgres",
                             password=os.environ["PGPASSWORD"], connect_timeout=5) as conn:
            conn.execute("CREATE TEMP TABLE postings(term text,doc bigint,field smallint,positions integer[],PRIMARY KEY(term,doc,field))")
            conn.execute("CREATE TEMP TABLE lengths(doc bigint PRIMARY KEY,tokens integer)")
            conn.execute("CREATE TEMP TABLE sources(doc bigint PRIMARY KEY,id text,source_revision text,source_path text,source_start_line integer,source_end_line integer,declaration_hint text,text text)")
            conn.execute("INSERT INTO lengths VALUES (1,8),(2,6),(3,5),(4,7)")
            conn.execute("INSERT INTO sources SELECT d,'id'||d,'rev','test.lean',d::integer,d::integer,NULL,'text' FROM generate_series(1,4) d")
            conn.execute("""INSERT INTO postings VALUES
              ('t',1,0,ARRAY[0,4]),('real',1,0,ARRAY[1,5]),('cos',1,0,ARRAY[2,6]),
              ('t',2,0,ARRAY[0]),('real',2,0,ARRAY[2]),('cos',2,0,ARRAY[3]),
              ('t',3,0,ARRAY[0]),('real',3,1,ARRAY[1]),('cos',3,1,ARRAY[2]),
              ('t',4,1,ARRAY[0,1]),('real',4,1,ARRAY[2]),('cos',4,1,ARRAY[3])""")
            for phrases in ([["t","real","cos"]], [["t","t","real"]], [["t","real"],["cos"]],
                            [["real"],["cos"]], [["not-present","cos"]], [["t","real"],["missing"]]):
                for mode in ("OR","AND"):
                    with self.subTest(phrases=phrases,mode=mode):
                        old = ranked_hydrated(conn, phrases, mode, 5)
                        new = ranked_hydrated(conn, phrases, mode, 5, indexed_phrase=True)
                        self.assertEqual(new, old)
                        if phrases == [["t","real","cos"]]:
                            self.assertEqual({row[0] for row in new}, {"id1","id4"})

    def test_local_topk_retains_score_ties_before_source_join(self):
        statement = _ranked_statement(keys_only=True, indexed_phrase=True)
        self.assertIn("candidate_postings AS NOT MATERIALIZED", statement)
        self.assertIn("ROWS WITH TIES", statement)
        self.assertIn("FROM top_scores r JOIN sources s", statement)
        self.assertEqual(statement.count("%s"), 4)
        self.assertNotIn("WITH TIES", _ranked_statement(keys_only=True))

    def test_local_search_disables_jit_only_in_read_transaction(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, patch

        from pg_reader.reader import search_generation

        conn = Mock()
        with (patch("pg_reader.reader.open_generation", return_value=nullcontext((Mock(), Mock()))),
              patch("pg_reader.reader.search_connection", return_value=[])):
            self.assertEqual(search_generation(conn, Mock(), "identity", "test", indexed_phrase=True), [])
            conn.execute.assert_called_once_with("SET LOCAL jit=off")
            conn.reset_mock()
            self.assertEqual(search_generation(conn, Mock(), "identity", "test"), [])
            conn.execute.assert_not_called()

    @unittest.skipUnless(os.environ.get("RS_LOCAL_COPY_FIXTURE") == "1", "disposable PostgreSQL required")
    def test_topk_ties_across_boundary_match_remote_ranker(self):
        import psycopg
        from pg_reader.reader import ranked_hydrated

        with psycopg.connect(host="127.0.0.1", port=os.environ["PGPORT"],
                             dbname="repo_search_ci", user="postgres",
                             password=os.environ["PGPASSWORD"], connect_timeout=5) as conn:
            conn.execute("CREATE TEMP TABLE postings(term text,doc bigint,field smallint,positions integer[],PRIMARY KEY(term,doc,field))")
            conn.execute("CREATE TEMP TABLE lengths(doc bigint PRIMARY KEY,tokens integer)")
            conn.execute("CREATE TEMP TABLE sources(doc bigint PRIMARY KEY,id text,source_revision text,source_path text,source_start_line integer,source_end_line integer,declaration_hint text,text text)")
            conn.execute("INSERT INTO lengths SELECT d,8 FROM generate_series(1,8) d")
            conn.execute("""INSERT INTO sources SELECT d,'id'||d,'rev',
                CASE WHEN d IN (3,4,5) THEN 'A.lean' ELSE 'Z.lean' END,
                CASE WHEN d=3 THEN 2 ELSE 1 END,3,NULL,'text'
                FROM generate_series(1,8) d""")
            conn.execute("INSERT INTO postings SELECT 'word',d,0,ARRAY[0] FROM generate_series(1,8) d")
            for limit in (1,2,3,5,8,10):
                with self.subTest(limit=limit):
                    old = ranked_hydrated(conn,[["word"]],"OR",limit)
                    new = ranked_hydrated(conn,[["word"]],"OR",limit,indexed_phrase=True)
                    self.assertEqual(new,old)
                    self.assertEqual([r[0] for r in new],["id4","id5","id3","id1","id2","id6","id7","id8"][:limit])
            self.assertEqual(ranked_hydrated(conn,[["absent"]],"OR",1,indexed_phrase=True),[])

    def test_runtime_sql_filters_postings_by_bound_query_terms(self):
        statement = _ranked_statement()
        self.assertIn("candidate_postings AS MATERIALIZED", statement)
        self.assertIn("FROM postings WHERE term = ANY(%s::text[])", statement)
        self.assertIn("JOIN candidate_postings p", statement)
        self.assertIn("FROM candidate_postings next", statement)

    def test_narrow_ranking_hydrates_only_selected_docs_in_rank_order(self):
        from unittest.mock import Mock

        from pg_reader.reader import ranked_hydrated
        conn = Mock()
        keys = [(7, -2.0, "B.lean", 2), (3, -1.0, "A.lean", 1)]
        docs = [(3, "a", "rev", "A.lean", 1, 3, None, "A"),
                (7, "b", "rev", "B.lean", 2, 4, "lemma", "B")]
        conn.execute.side_effect = [Mock(fetchall=Mock(return_value=keys)), Mock(fetchall=Mock(return_value=docs))]
        self.assertEqual(ranked_hydrated(conn, [["theorem"]], "OR", 2),
                         [(*docs[1][1:], -2.0), (*docs[0][1:], -1.0)])
        self.assertEqual(conn.execute.call_args.args[1], ([7, 3],))
        self.assertNotIn("s.text", _ranked_statement(keys_only=True))

    def test_hydration_fails_closed_on_missing_duplicate_extra_or_changed_keys(self):
        from unittest.mock import Mock

        from pg_reader.reader import ranked_hydrated

        from theseus_repo_search.errors import RepoSearchError
        keys = [(7, -2.0, "B.lean", 2)]
        row = (7, "b", "rev", "B.lean", 2, 4, None, "B")
        for docs in ([], [row,row], [row,(8,*row[1:])], [(7,"b","rev","C.lean",2,4,None,"B")]):
            with self.subTest(docs=docs):
                conn = Mock()
                conn.execute.side_effect = [Mock(fetchall=Mock(return_value=keys)), Mock(fetchall=Mock(return_value=docs))]
                with self.assertRaises(RepoSearchError) as caught:
                    ranked_hydrated(conn, [["theorem"]], "OR", 1)
                self.assertEqual(caught.exception.code, "BLOCKED_PROJECTION_INTEGRITY")
        conn = Mock()
        conn.execute.return_value.fetchall.return_value = []
        self.assertEqual(ranked_hydrated(conn, [["theorem"]], "OR", 1), [])
        self.assertEqual(conn.execute.call_count, 1)

    def test_search_generation_uses_bounded_hydration_for_lexical_read(self):
        from contextlib import nullcontext
        from unittest.mock import Mock, patch

        from pg_reader.reader import search_generation
        conn, item, lookup, provenance = Mock(), Mock(), Mock(), Mock()
        rows = [("id", "rev", "path", 1, 2, None, "text", -1.0)]
        def lexical_control(_lookup, _query, **kwargs):
            return kwargs["lexical_reader"](["theorem"], "OR", 1)
        with (patch("pg_reader.reader.open_generation", return_value=nullcontext((lookup, provenance))),
              patch("pg_reader.reader.search_connection", side_effect=lexical_control),
              patch("pg_reader.reader.ranked_hydrated", return_value=rows) as hydrated):
            self.assertEqual(search_generation(conn, item, "identity", "theorem", limit=1), rows)
            hydrated.assert_called_once_with(conn, [["theorem"]], "OR", 1, indexed_phrase=False)
            conn.execute.assert_not_called()

    def test_invalid_ranking_bounds_rejected_before_query(self):
        from unittest.mock import Mock

        from pg_reader.reader import ranked_hydrated

        for operator, count in (("OR", 0), ("AND", 51), ("INVALID", 10)):
            with self.subTest(operator=operator, count=count):
                conn = Mock()
                with self.assertRaisesRegex(ValueError, "invalid ranked query bounds"):
                    ranked_hydrated(conn, [["theorem"]], operator, count)
                conn.execute.assert_not_called()

    def test_invalid_ranked_keys_rejected_before_hydration(self):
        from unittest.mock import Mock

        from pg_reader.reader import ranked_hydrated

        from theseus_repo_search.errors import RepoSearchError

        first = (7, -2.0, "B.lean", 2)
        second = (3, -1.0, "A.lean", 1)
        for keys, count in (([first, second], 1), ([first, first], 2)):
            with self.subTest(keys=keys, count=count):
                conn = Mock()
                conn.execute.return_value.fetchall.return_value = keys
                with self.assertRaises(RepoSearchError) as caught:
                    ranked_hydrated(conn, [["theorem"]], "OR", count)
                self.assertEqual(caught.exception.code, "BLOCKED_PROJECTION_INTEGRITY")
                self.assertEqual(conn.execute.call_count, 1)
                self.assertEqual(conn.execute.call_args.args[1][-1], count)

    def test_runtime_terms_are_deduplicated_in_first_seen_order(self):
        phrases = [["alpha"], ["beta", "alpha"], ["beta", "gamma"]]
        self.assertEqual(_runtime_terms(phrases), ["alpha", "beta", "gamma"])


    @unittest.skipUnless(os.environ.get("RS_LOCAL_COPY_FIXTURE") == "1", "disposable PostgreSQL required")
    def test_context_batch_matches_exact_reads_and_defers_large_rows(self):
        import psycopg
        from pg_reader.lookup_contract import context_batch_statement
        from pg_reader.reader import LookupConnection

        from theseus_repo_search.retrieval import _node_row_by_id, _source_row_for_node

        with psycopg.connect(host="127.0.0.1", port=os.environ["PGPORT"],
                             dbname="repo_search_ci", user="postgres",
                             password=os.environ["PGPASSWORD"], connect_timeout=5) as conn:
            conn.execute("CREATE TEMP TABLE nodes(id text PRIMARY KEY,name text,module text,source_path text,source_start_line int,source_end_line int,source_revision text)")
            conn.execute("CREATE TEMP TABLE sources(id text PRIMARY KEY,source_revision text,source_path text,source_start_line int,source_end_line int,declaration_hint text,text text)")
            nodes = [
                ("lean:A.x", "x", "A", "A.lean", 1, 2, "rev"),
                ("lean:B.x", "x", "B", "B.lean", 1, 2, "rev"),
                ("lean:C.x", "x", "C", "C.lean", 1, 2, "rev"),
                ("lean:D.x", "x", "D", None, None, None, "rev"),
                ("lean:E.x", "x", "E", "E.lean", 1, 2, "rev"),
                ("lean:F.x", "x", "F", "F.lean", 1, 2, "rev"),
            ]
            with conn.cursor() as cursor:
                cursor.executemany("INSERT INTO nodes VALUES (%s,%s,%s,%s,%s,%s,%s)", nodes)
            with conn.cursor() as cursor:
                cursor.executemany("INSERT INTO sources VALUES (%s,%s,%s,%s,%s,%s,%s)", [
                    ("a","rev","A.lean",1,2,"A.x","qualified"),
                    ("b","rev","B.lean",1,2,"x","unqualified"),
                    ("c1","rev","C.lean",1,2,"x","ambiguous 1"),
                    ("c2","rev","C.lean",1,2,"x","ambiguous 2"),
                    ("e","rev","E.lean",1,2,"x","large"*5000),
                    ("f","rev","F.lean",1,3,"x","wrong extent"),
                ])
            lookup = LookupConnection(conn, {}, {})
            ids = [node[0] for node in nodes] + ["lean:Missing"]
            for exact, qualified in ((False,False),(True,False),(True,True)):
                for batch in (ids[:4],ids[4:]):
                    rows = lookup.execute(context_batch_statement(len(batch), exact, qualified), tuple(batch)).fetchall()
                    by_node = {r[0]: r for r in rows}
                    self.assertEqual(set(by_node), set(batch) - {"lean:Missing"} - ({"lean:E.x"} if exact and "lean:E.x" in batch else set()))
                    for node_id, row in by_node.items():
                        original = _node_row_by_id(lookup,node_id,revision_column="source_revision")
                        self.assertEqual(row[:7], original)
                        if exact:
                            bound = _source_row_for_node(lookup,original,revision_column="source_revision",
                                                         require_bound_location=True,allow_qualified_hint=qualified)
                            self.assertEqual(row[7:], bound if bound is not None else (None,)*7)


    @unittest.skipUnless(os.environ.get("RS_LOCAL_COPY_FIXTURE") == "1", "disposable PostgreSQL required")
    def test_request_session_preserves_read_transactions_and_discards_failed_connection(self):
        from contextlib import contextmanager

        import psycopg
        from pg_reader.local_session import local_read_session
        from psycopg.pq import TransactionStatus

        opened = []

        @contextmanager
        def connect(_):
            with psycopg.connect(host="127.0.0.1", port=os.environ["PGPORT"],
                                 dbname="repo_search_ci", user="postgres",
                                 password=os.environ["PGPASSWORD"], connect_timeout=5,
                                 autocommit=True) as conn:
                opened.append(conn)
                yield conn

        with local_read_session(connect, workers=2) as borrow:
            with borrow(None) as first:
                before = first.execute("SHOW search_path").fetchone()
                with first.transaction():
                    first.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    first.execute("SET LOCAL search_path = pg_catalog, pg_temp")
                    self.assertEqual(first.execute("SHOW transaction_read_only").fetchone(), ("on",))
                    self.assertEqual(first.execute("SHOW transaction_isolation").fetchone(), ("repeatable read",))
            with borrow(None) as second:
                self.assertIs(first, second)
                self.assertEqual(second.info.transaction_status, TransactionStatus.IDLE)
                self.assertEqual(second.execute("SHOW search_path").fetchone(), before)
            with self.assertRaises(psycopg.errors.DivisionByZero), borrow(None) as failed, failed.transaction():
                failed.execute("SELECT 1/0")
            self.assertTrue(first.closed)
            with borrow(None) as replacement:
                self.assertIsNot(replacement, first)
                self.assertEqual(replacement.execute("SELECT 1").fetchone(), (1,))
        self.assertEqual(len(opened), 2)
        self.assertTrue(all(conn.closed for conn in opened))


if __name__ == "__main__":
    unittest.main()
