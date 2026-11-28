"""Producer/consumer agreement on raw dependency receipt boundaries."""
import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from tests.test_artifact import PRODUCER, SCOPE, SOURCE_COMMIT, write_sample
from theseus_repo_search.artifact import _validate_authority_receipt_bytes
from theseus_repo_search.cli import _verify_raw_depgraph_receipt
from theseus_repo_search.errors import RepoSearchError


class RawReceiptContractTests(unittest.TestCase):
    def test_git_receipt_rejects_ambiguous_or_unknown_fields_at_both_boundaries(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            manifest = write_sample(root / "artifact")
            raw = root / "raw.json"
            raw.write_bytes(b'{"nodes":[],"edges":[]}')
            payload = {
                "schema": "theseus.raw-depgraph-receipt.v2",
                "source": {"repo": manifest.source_repo, "commit": SOURCE_COMMIT,
                           "subdir": manifest.source_subdir},
                "scope": {"root_modules": list(SCOPE.root_modules)},
                "producer": {"kind": PRODUCER.kind, "tool_repo": PRODUCER.tool_repo,
                             "tool_commit": PRODUCER.tool_commit, "tool_hash": PRODUCER.tool_hash},
                "observed": {"lean_toolchain": "leanprover/lean4:v4.33.1"},
                "raw_depgraph": {"sha256": sha256(raw.read_bytes()).hexdigest()},
            }
            valid = json.dumps(payload).encode()
            receipt = root / "receipt.json"

            def producer(data):
                receipt.write_bytes(data)
                return _verify_raw_depgraph_receipt(
                    receipt, raw, source_repo=manifest.source_repo,
                    source_commit=SOURCE_COMMIT, source_subdir=manifest.source_subdir,
                    root_modules=SCOPE.root_modules, producer_kind=PRODUCER.kind,
                    producer_tool_repo=PRODUCER.tool_repo, producer_tool_commit=PRODUCER.tool_commit,
                    producer_tool_hash=PRODUCER.tool_hash,
                )

            self.assertIsNone(producer(valid))
            self.assertEqual(_validate_authority_receipt_bytes(valid, manifest), payload["raw_depgraph"]["sha256"])
            for data in (
                b'{"schema":"conflicting",' + valid[1:],
                json.dumps({**payload, "materialization": {"forged": True}}).encode(),
                valid.replace(b'"lean_toolchain":', b'"lean_toolchain":"other","lean_toolchain":'),
            ):
                for check in (producer, lambda b: _validate_authority_receipt_bytes(b, manifest)):
                    with self.subTest(data=data[:100], check=check), self.assertRaises(RepoSearchError):
                        check(data)

    def test_archive_receipt_rejects_ambiguous_or_unknown_fields_at_both_boundaries(self):
        from tests.test_artifact import write_v2_archive_fixture
        from theseus_repo_search.artifact import load_artifact
        from theseus_repo_search.cli import _verify_archive_raw_depgraph_receipt_bytes
        from theseus_repo_search.producer_config import LeanArchiveSource

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            write_v2_archive_fixture(root)
            manifest = load_artifact(root)[0]
            authority = manifest.source_authority
            source = LeanArchiveSource.from_dict({
                "schema": "theseus.lean-archive-source.v1", "source_id": "fixture",
                "archive_url": authority.url, "archive_sha256": authority.sha256,
                "archive_format": authority.format, "source_subdir": authority.subdir,
                "root_modules": list(manifest.scope.root_modules), "build_target": "Regular",
                "exclude_source_prefixes": [],
            })
            raw = b'{"nodes":[],"edges":[]}'
            payload = {
                "schema": "theseus.raw-depgraph-receipt.v3",
                "source": {"kind": "archive", "url": authority.url, "sha256": authority.sha256,
                           "format": authority.format, "subdir": authority.subdir},
                "scope": {"root_modules": list(manifest.scope.root_modules)},
                "producer": {"kind": PRODUCER.kind, "tool_repo": PRODUCER.tool_repo,
                             "tool_commit": PRODUCER.tool_commit, "tool_hash": PRODUCER.tool_hash},
                "materialization": {"tree_sha256": "d" * 64, "member_manifest_sha256": "e" * 64},
                "observed": {"lean_toolchain": "leanprover/lean4:v4.33.1"},
                "raw_depgraph": {"sha256": sha256(raw).hexdigest()},
            }
            valid = json.dumps(payload).encode()

            def producer(data):
                _verify_archive_raw_depgraph_receipt_bytes(
                    data, raw, source=source, tree_sha256="d" * 64,
                    member_manifest_sha256="e" * 64, producer_kind=PRODUCER.kind,
                    producer_tool_repo=PRODUCER.tool_repo, producer_tool_commit=PRODUCER.tool_commit,
                    producer_tool_hash=PRODUCER.tool_hash,
                )

            producer(valid)
            self.assertEqual(_validate_authority_receipt_bytes(valid, manifest), payload["raw_depgraph"]["sha256"])
            for data in (
                b'{"schema":"conflicting",' + valid[1:],
                json.dumps({**payload, "shards": []}).encode(),
                valid.replace(b'"lean_toolchain":', b'"lean_toolchain":"other","lean_toolchain":'),
            ):
                for check in (producer, lambda b: _validate_authority_receipt_bytes(b, manifest)):
                    with self.subTest(data=data[:100], check=check), self.assertRaises(RepoSearchError):
                        check(data)
