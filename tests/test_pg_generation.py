"""Pure generation identity contract (no database or cloud credentials)."""
import tempfile
import unittest
from pathlib import Path

from theseus_repo_search.pg_generation import (
    build_manifest,
    generation_id,
    generation_schema,
)


class GenerationIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.stage = Path(self.temp.name)
        for name in ("meta", "nodes", "sources", "lengths", "postings"):
            (self.stage / (name + ".csv")).write_bytes((name + "\r\n").encode())
        self.artifact = "a" * 64
        self.pin = "b" * 64

    def manifest(self):
        return build_manifest(self.stage, source_id="fixture", artifact_identity=self.artifact,
                              split_pin=self.pin, layout_sha256="c" * 64)

    def test_identity_is_deterministic_and_fits_postgresql_identifier(self):
        first = generation_id(self.manifest())
        self.assertEqual(first, generation_id(self.manifest()))
        schema = generation_schema(first)
        self.assertRegex(schema, r"^rs_pg_[a-z2-7]{52}$")
        self.assertLessEqual(len(schema), 63)

    def test_changed_bytes_or_accepted_pin_produce_different_generation(self):
        first = generation_id(self.manifest())
        (self.stage / "sources.csv").write_bytes(b"changed")
        second = generation_id(self.manifest())
        self.assertNotEqual(first, second)
        self.pin = "d" * 64
        self.assertNotEqual(second, generation_id(self.manifest()))

    def test_untrusted_stage_link_rejected(self):
        (self.stage / "sources.csv").unlink()
        (self.stage / "sources.csv").symlink_to(self.stage / "nodes.csv")
        with self.assertRaisesRegex(ValueError, "stage file"):
            self.manifest()

    def test_invalid_identity_rejected(self):
        self.pin = "wrong"
        with self.assertRaisesRegex(ValueError, "identity"):
            self.manifest()
