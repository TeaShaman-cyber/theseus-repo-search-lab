"""Deterministic canonical encoding and bounded block controls."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from block_readback import block_digests, encode_field, row_digest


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
