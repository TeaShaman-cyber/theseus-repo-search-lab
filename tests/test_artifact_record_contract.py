"""Closed structural contract for v1/v2 artifacts (#254)."""
import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from tests.test_artifact import write_sample, write_v2_archive_fixture
from theseus_repo_search.artifact import load_artifact
from theseus_repo_search.errors import RepoSearchError


class ArtifactRecordContractTests(unittest.TestCase):
    def test_manifest_rejects_unknown_fields_at_every_object_boundary(self):
        for writer in (write_sample, write_v2_archive_fixture):
            for path in ((), ("source",), ("producer",), ("scope",), ("members",),
                         ("counts",), ("members", "nodes"), ("members", "edges"),
                         ("members", "sources"), ("members", "authority_receipt")):
                with self.subTest(writer=writer.__name__, path=path), tempfile.TemporaryDirectory() as d:
                    p = Path(d)
                    writer(p)
                    manifest = p / "manifest.json"
                    data = json.loads(manifest.read_text())
                    target = data
                    for key in path:
                        target = target[key]
                    target["unknown_authority"] = True
                    manifest.write_text(json.dumps(data))
                    with self.assertRaises(RepoSearchError):
                        load_artifact(p)

    def test_rehashed_records_cannot_add_unrecognized_fields(self):
        for member in ("nodes", "edges", "sources"):
            with self.subTest(member=member), tempfile.TemporaryDirectory() as d:
                p = Path(d)
                write_sample(p)
                target = p / f"{member}.jsonl"
                rows = [json.loads(line) for line in target.read_text().splitlines()]
                rows[0]["unknown_authority"] = True
                content = "".join(json.dumps(row) + "\n" for row in rows).encode()
                target.write_bytes(content)
                manifest = p / "manifest.json"
                data = json.loads(manifest.read_text())
                data["members"][member]["sha256"] = sha256(content).hexdigest()
                manifest.write_text(json.dumps(data))
                with self.assertRaises(RepoSearchError):
                    load_artifact(p)

    def test_legacy_optional_manifest_fields_still_load(self):
        for writer in (write_sample, write_v2_archive_fixture):
            with self.subTest(writer=writer.__name__), tempfile.TemporaryDirectory() as d:
                p = Path(d)
                writer(p)
                manifest = p / "manifest.json"
                data = json.loads(manifest.read_text())
                data["members"].pop("authority_receipt", None)
                data["scope"].pop("exclude_source_prefixes", None)
                manifest.write_text(json.dumps(data))
                self.assertIsNone(load_artifact(p)[0].authority_receipt_sha256)
