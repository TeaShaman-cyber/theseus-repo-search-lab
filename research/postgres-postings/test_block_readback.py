"""Deterministic canonical encoding and bounded block controls."""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from block_readback import block_digests, encode_field, row_digest, verify_local_rows


class BlockReadbackTests(unittest.TestCase):
    def test_utf8_length_and_null_distinct_from_empty(self):
        self.assertEqual(encode_field(None), b'N')
        self.assertEqual(encode_field(''), b'V0:')
        self.assertEqual(encode_field('π'), b'V2:\xcf\x80')
        self.assertNotEqual(row_digest(['ab', 'c']), row_digest(['a', 'bc']))
        self.assertNotEqual(row_digest([None, '']), row_digest(['', None]))

    def test_block_order_count_and_partial_tail(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'fixture.csv'
            path.write_bytes(b'a,b\r\n"c,d",\\N\r\ne,""\r\n')
            first = hashlib.sha256(row_digest(['a','b']) + row_digest(['c,d',None])).hexdigest()
            second = hashlib.sha256(row_digest(['e',''])).hexdigest()
            self.assertEqual(list(block_digests(path, 2, block_size=2)), [(0,2,first),(1,1,second)])
            with self.assertRaises(ValueError):
                list(block_digests(path, 3))

    def test_empty_and_changed_row(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'fixture.csv'
            path.write_text('')
            self.assertEqual(list(block_digests(path, 2)), [])
            path.write_text('x,y\n')
            old = list(block_digests(path, 2))
            path.write_text('x,z\n')
            self.assertNotEqual(list(block_digests(path, 2)), old)

    def test_local_copy_exact_values_and_cardinality(self):
        with tempfile.TemporaryDirectory() as d:
            stage = Path(d)
            (stage / "meta.csv").write_bytes(b'a,\\N\r\nb,""\r\n')
            conn = MagicMock()
            copy = conn.cursor.return_value.copy.return_value.__enter__.return_value
            with patch("block_readback.COLUMNS", {"meta": ("key", "value")}), patch("block_readback.verify_columns") as columns:
                copy.rows.return_value = iter([("a", None), ("b", "")])
                self.assertEqual(verify_local_rows(conn, stage, "fixture"), {"meta": 2})
                columns.assert_called_once_with(conn, "fixture", "meta", compact=False)
                copy.set_types.assert_called_once_with(["text", "text"])
                for rows in ([("a", ""), ("b", "")], [("a", r"\N"), ("b", "")],
                             [("a", None)], [("a", None), ("b", ""), ("c", "")]):
                    copy.rows.return_value = iter(rows)
                    with self.subTest(rows=rows), self.assertRaises(ValueError):
                        verify_local_rows(conn, stage, "fixture")

    @unittest.skipUnless(os.environ.get("RS_LOCAL_COPY_FIXTURE") == "1", "explicit disposable PostgreSQL fixture required")
    def test_local_copy_numeric_order_on_postgres(self):
        import psycopg

        with tempfile.TemporaryDirectory() as d:
            stage = Path(d)
            (stage / "lengths.csv").write_text("1,11\n2,22\n10,100\n")
            with psycopg.connect(
                host="127.0.0.1", port=os.environ["PGPORT"],
                dbname="repo_search_ci", user="postgres",
                password=os.environ["PGPASSWORD"], connect_timeout=5,
            ) as conn:
                conn.execute("CREATE TEMP TABLE lengths(doc bigint, tokens integer)")
                conn.execute("INSERT INTO lengths VALUES (10,100),(2,22),(1,11)")
                with patch("block_readback.COLUMNS", {"lengths": ("doc", "tokens")}):
                    self.assertEqual(verify_local_rows(conn, stage, "pg_temp"), {"lengths": 3})
