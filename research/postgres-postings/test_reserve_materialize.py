"""Local reserve loader invariants independent of a live DB."""
import os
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


class PhysicalIndexTests(unittest.TestCase):
    def test_existing_index_requires_exact_valid_shape(self):
        from physical_indexes import ensure_source_index

        from theseus_repo_search.pg_generation import generation_schema

        schema = generation_schema("a"*64)
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = (False,)
        with self.assertRaises(ValueError):
            ensure_source_index(conn, schema)
        conn.execute.return_value.fetchone.return_value = (True,)
        ensure_source_index(conn, schema)
        self.assertIn("CREATE INDEX IF NOT EXISTS", conn.execute.call_args_list[-2].args[0].as_string())
        self.assertIn("indisvalid", conn.execute.call_args.args[0])

    def test_invalid_schema_rejected_without_sql(self):
        from physical_indexes import ensure_source_index

        conn = Mock()
        with self.assertRaises(ValueError):
            ensure_source_index(conn, "public")
        conn.execute.assert_not_called()

    @unittest.skipUnless(os.environ.get("RS_LOCAL_COPY_FIXTURE") == "1", "disposable PostgreSQL required")
    def test_real_postgres_index_is_idempotent_and_preserves_rows(self):
        import psycopg
        from physical_indexes import INDEX, ensure_source_index
        from psycopg import sql

        from theseus_repo_search.pg_generation import generation_schema

        schema = generation_schema("f"*64)
        with psycopg.connect(host="127.0.0.1", port=os.environ["PGPORT"],
                             dbname="repo_search_ci", user="postgres",
                             password=os.environ["PGPASSWORD"], connect_timeout=5,
                             autocommit=True) as conn, conn.transaction(force_rollback=True):
            table = sql.Identifier(schema, "sources")
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("CREATE TABLE {}(id int PRIMARY KEY, source_path text, source_start_line int, source_end_line int, declaration_hint text)").format(table))
            conn.execute(sql.SQL("INSERT INTO {} SELECT i,'file'||i,1,2,'x' FROM generate_series(1,10000) i").format(table))
            conn.execute(sql.SQL("ANALYZE {}").format(table))
            query = sql.SQL("SELECT id FROM {} WHERE source_path=%s AND source_start_line=%s AND source_end_line=%s").format(table)
            params = ("file500",1,2)
            before = conn.execute(query, params).fetchall()
            ensure_source_index(conn, schema)
            ensure_source_index(conn, schema)
            self.assertEqual(conn.execute(query, params).fetchall(), before)
            plan = conn.execute(sql.SQL("EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON) ") + query, params).fetchone()[0]
            self.assertIn(INDEX, str(plan))
            with conn.transaction(force_rollback=True):
                conn.execute(sql.SQL("DROP INDEX {}").format(sql.Identifier(schema, INDEX)))
                conn.execute(sql.SQL("CREATE INDEX {} ON {}(id)").format(sql.Identifier(INDEX), table))
                with self.assertRaises(ValueError):
                    ensure_source_index(conn, schema)


class SuffixIndexTests(unittest.TestCase):
    def test_local_lookup_selects_reversed_expression_only_for_unescaped_suffix(self):
        from pg_reader.reader import LookupConnection

        conn = Mock()
        statement = "SELECT id FROM nodes WHERE id LIKE ? ORDER BY id"
        local = LookupConnection(conn, {}, {}, indexed_suffix=True)
        local.execute(statement, ("%.Foo",))
        self.assertIn("reverse(translate(id,", conn.execute.call_args.args[0].as_string())
        self.assertEqual(conn.execute.call_args.args[1], ("%.Foo",))
        remote = LookupConnection(conn, {}, {})
        remote.execute(statement, ("%.Foo",))
        self.assertNotIn("reverse(", conn.execute.call_args.args[0].as_string())
        local.execute("SELECT id FROM nodes WHERE name = ? OR id LIKE ? ESCAPE '^' ORDER BY id", ("Foo", "%.Foo"))
        self.assertNotIn("reverse(", conn.execute.call_args.args[0].as_string())

    @unittest.skipUnless(os.environ.get("RS_LOCAL_COPY_FIXTURE") == "1", "disposable PostgreSQL required")
    def test_real_postgres_reverse_suffix_parity_and_index_usage(self):
        import sqlite3

        import psycopg
        from pg_reader.lookup_contract import LOCAL_SUFFIX, SUFFIX_STATEMENT
        from pg_reader.reader import LookupConnection
        from physical_indexes import SUFFIX_INDEX, ensure_suffix_index
        from psycopg import sql

        from theseus_repo_search.pg_generation import generation_schema

        schema = generation_schema("e"*64)
        ids = ["lean:A.Foo", "lean:B.foo", "lean:A.F_o", "lean:A.F%o",
               "lean:A.«has space»", "lean:A.Σ", "lean:A.σ", "lean:A.Ё", "lean:A.ё",
               r"lean:A.a\b", "lean:A.x_y", "lean:A.é", "lean:A.e\u0301"]
        patterns = ["%.Foo", "%.F_o", "%.F%o", "%._", "%.«has space»", "%.Σ", "%.σ",
                    "%.Ё", "%.ё", r"%.a\b", "%.x_y", "%.é", "%.e\u0301", "%", "%absent", ""]
        with psycopg.connect(host="127.0.0.1", port=os.environ["PGPORT"],
                             dbname="repo_search_ci", user="postgres",
                             password=os.environ["PGPASSWORD"], connect_timeout=5,
                             autocommit=True) as conn, conn.transaction(force_rollback=True):
            table = sql.Identifier(schema, "nodes")
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("CREATE TABLE {}(id text PRIMARY KEY)").format(table))
            conn.execute(sql.SQL("INSERT INTO {} SELECT 'lean:S.n'||i FROM generate_series(1,10000) i").format(table))
            conn.execute(sql.SQL("INSERT INTO {} SELECT unnest(%s::text[])").format(table), (ids,))
            conn.execute(sql.SQL("SET LOCAL search_path=pg_catalog,{},pg_temp").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("ANALYZE {}").format(table))
            ensure_suffix_index(conn, schema)
            ensure_suffix_index(conn, schema)
            normal, reversed_lookup = LookupConnection(conn, {}, {}), LookupConnection(conn, {}, {}, indexed_suffix=True)
            with sqlite3.connect(":memory:") as fixture:
                fixture.execute("CREATE TABLE nodes(id text PRIMARY KEY)")
                fixture.executemany("INSERT INTO nodes VALUES (?)", [(i,) for i in ids])
                for i in range(1,10001):
                    fixture.execute("INSERT INTO nodes VALUES (?)", ("lean:S.n"+str(i),))
                for pattern in patterns:
                    with self.subTest(pattern=pattern):
                        expected = fixture.execute(SUFFIX_STATEMENT, (pattern,)).fetchall()
                        self.assertEqual(normal.execute(SUFFIX_STATEMENT,(pattern,)).fetchall(), expected)
                        self.assertEqual(reversed_lookup.execute(SUFFIX_STATEMENT,(pattern,)).fetchall(), expected)
            plan = conn.execute(sql.SQL("EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON) "+LOCAL_SUFFIX), ("%.Foo",)).fetchone()[0]
            self.assertIn(SUFFIX_INDEX, str(plan))
            with conn.transaction(force_rollback=True):
                conn.execute(sql.SQL("DROP INDEX {}").format(sql.Identifier(schema, SUFFIX_INDEX)))
                conn.execute(sql.SQL("CREATE INDEX {} ON {}(id)").format(sql.Identifier(SUFFIX_INDEX), table))
                with self.assertRaises(ValueError):
                    ensure_suffix_index(conn, schema)


class NameIndexTests(unittest.TestCase):
    def test_local_indexes_include_name_index(self):
        from physical_indexes import ensure_local_indexes

        from theseus_repo_search.pg_generation import generation_schema

        schema = generation_schema("a"*64)
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = (True,)
        ensure_local_indexes(conn, schema)
        statements = [str(call.args[0]) for call in conn.execute.call_args_list]
        self.assertTrue(any("rs_nodes_name_idx" in stmt and "CREATE INDEX" in stmt for stmt in statements))

    def test_name_index_rejects_invalid_schema_and_wrong_shape(self):
        from physical_indexes import ensure_name_index

        from theseus_repo_search.pg_generation import generation_schema

        conn = Mock()
        with self.assertRaises(ValueError):
            ensure_name_index(conn, "public")
        conn.execute.assert_not_called()
        conn.execute.return_value.fetchone.return_value = (False,)
        with self.assertRaises(ValueError):
            ensure_name_index(conn, generation_schema("a"*64))

    @unittest.skipUnless(os.environ.get("RS_LOCAL_COPY_FIXTURE") == "1", "disposable PostgreSQL required")
    def test_real_name_index_preserves_lookup_and_rejects_wrong_index(self):
        import psycopg
        from physical_indexes import NAME_INDEX, ensure_name_index
        from psycopg import sql

        from theseus_repo_search.pg_generation import generation_schema

        schema = generation_schema("d"*64)
        with psycopg.connect(host="127.0.0.1", port=os.environ["PGPORT"],
                             dbname="repo_search_ci", user="postgres",
                             password=os.environ["PGPASSWORD"], connect_timeout=5,
                             autocommit=True) as conn, conn.transaction(force_rollback=True):
            table = sql.Identifier(schema, "nodes")
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("CREATE TABLE {}(id text PRIMARY KEY, name text NOT NULL)").format(table))
            conn.execute(sql.SQL("INSERT INTO {} SELECT 'lean:S.n'||i,'n'||i FROM generate_series(1,10000) i").format(table))
            conn.execute(sql.SQL("INSERT INTO {} VALUES ('lean:A.Foo','Foo'),('lean:B.Foo','Foo'),('lean:C.foo','foo')").format(table))
            conn.execute(sql.SQL("ANALYZE {}").format(table))
            query = sql.SQL('SELECT id FROM {} WHERE name=%s ORDER BY id COLLATE "C"').format(table)
            names = ("n500", "Foo", "foo", "absent")
            before = [conn.execute(query, (name,)).fetchall() for name in names]
            ensure_name_index(conn, schema)
            ensure_name_index(conn, schema)
            self.assertEqual([conn.execute(query, (name,)).fetchall() for name in names], before)
            plan = conn.execute(sql.SQL("EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON) ") + query, ("n500",)).fetchone()[0]
            self.assertIn(NAME_INDEX, str(plan))
            with conn.transaction(force_rollback=True):
                conn.execute(sql.SQL("DROP INDEX {}").format(sql.Identifier(schema, NAME_INDEX)))
                conn.execute(sql.SQL("CREATE INDEX {} ON {}(id)").format(sql.Identifier(NAME_INDEX), table))
                with self.assertRaises(ValueError):
                    ensure_name_index(conn, schema)
