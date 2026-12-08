import hashlib
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from dataclasses import replace
from pathlib import Path

from tests.test_artifact import ARCHIVE_SHA256, write_v2_archive_fixture
from theseus_repo_search.artifact import (
    artifact_identity,
    load_artifact,
    write_artifact,
)
from theseus_repo_search.cli import main
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.generated_source_links import load_source_links
from theseus_repo_search.model import (
    ArtifactScope,
    Edge,
    EvidenceGrade,
    Node,
    ProducerPin,
    SourceChunk,
)
from theseus_repo_search.projection import build_projection
from theseus_repo_search.retrieval import context


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class GeneratedSourceLinksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.db = root / "index.sqlite"
        self.sidecar = root / "links.json"
        self.rev = "a" * 40
        self.parent = "lean:Pkg.compute"
        self.field = "lean:Pkg.Shape.mk"
        self.eq = "lean:Pkg.compute.eq_def"
        texts = ["def compute : Nat := 1\n", "structure Shape where\n  value : Nat\n"]
        chunks = [
            SourceChunk(
                f"src:Pkg.lean:{a}:{b}",
                self.rev,
                "Pkg.lean",
                a,
                b,
                hint,
                text,
                digest(text.encode()),
            )
            for (a, b, hint), text in zip(
                [(1, 1, "compute"), (2, 3, "Shape")], texts, strict=True
            )
        ]
        nodes = [
            Node.from_lean(
                full_name=n.removeprefix("lean:"),
                name=n.split(".")[-1],
                kind=k,
                module="Pkg",
                source_commit=self.rev,
            )
            for n, k in [(self.parent, "def"), (self.field, "ctor"), (self.eq, "thm")]
        ]
        manifest = write_artifact(
            root / "artifact",
            nodes=nodes,
            edges=[
                Edge(
                    self.parent,
                    n,
                    "value_dependency",
                    EvidenceGrade.ELABORATED_VALUE_DEPENDENCY,
                    "example/tool@abc",
                )
                for n in [self.field, self.eq]
            ],
            sources=chunks,
            source_repo="example/repo",
            source_commit=self.rev,
            source_subdir="",
            producer=ProducerPin("lean-dep-viz", "example/tool", "abc", "f" * 64),
            scope=ArtifactScope(("Pkg",), "internal_only"),
            created_from_authoritative_commit=False,
        )
        build_projection(root / "artifact", self.db)
        self.payload = {
            "schema": "theseus.generated-source-links.v1",
            "artifact_identity": artifact_identity(manifest),
            "source_revision": self.rev,
            "native_receipt_sha256": "b" * 64,
            "links": [],
        }
        for node, chunk, line, parent in [
            (self.field, chunks[1], 2, None),
            (self.eq, chunks[0], 1, self.parent),
        ]:
            span = {
                "start_line": line,
                "start_column": 0,
                "end_line": line,
                "end_column": 5,
            }
            self.payload["links"].append(
                {
                    "node_id": node,
                    "module": "Pkg",
                    "relation": "equation_parent_range"
                    if parent
                    else "compiler_registered_range",
                    "parent_id": parent,
                    "span": span,
                    "selection": span,
                    "source_path": chunk.source_path,
                    "source_file_sha256": "c" * 64,
                    "chunk_id": chunk.id,
                    "chunk_sha256": chunk.content_sha256,
                }
            )

    def load(self):
        raw = json.dumps(self.payload).encode()
        self.sidecar.write_bytes(raw)
        return load_source_links(self.sidecar, expected_sha256=digest(raw))

    def test_recovers_exact_chunks_without_changing_graph_or_database(self):
        before = context(self.db, self.parent, token_budget=1000)
        self.assertEqual(
            {m["declaration_id"] for m in before["missing_source"]},
            {self.field, self.eq},
        )
        original = digest(self.db.read_bytes())
        after = context(
            self.db, self.parent, token_budget=1000, source_links=self.load()
        )
        self.assertEqual(after["missing_source"], [])
        self.assertEqual(after["graph_edges"], before["graph_edges"])
        chunks = {c["declaration_id"]: c for c in after["chunks"]}
        self.assertEqual(chunks[self.parent], before["chunks"][0])
        self.assertEqual(
            chunks[self.eq]["source_link"]["relation"], "equation_parent_range"
        )
        self.assertEqual(chunks[self.eq]["source_link"]["parent_id"], self.parent)
        self.assertEqual(
            chunks[self.field]["source_link"]["relation"], "compiler_registered_range"
        )
        self.assertEqual(digest(self.db.read_bytes()), original)

    def test_lazy_source_links_are_not_loaded_for_complete_ordinary_context(self):
        calls = []

        def load(_missing_node_ids):
            calls.append("load")
            raise RepoSearchError(
                "BLOCKED_SOURCE_LINK_INTEGRITY",
                "corrupt optional sidecar must not block ordinary context",
            )

        result = context(
            self.db,
            self.parent,
            depth=0,
            token_budget=1000,
            source_links_loader=load,
        )
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["missing_source"], [])
        self.assertEqual(calls, [])

    def test_lazy_source_links_load_once_only_after_ordinary_source_is_missing(self):
        calls = []

        def load(missing_node_ids):
            calls.append(missing_node_ids)
            return self.load()

        result = context(
            self.db,
            self.parent,
            depth=1,
            token_budget=1000,
            source_links_loader=load,
        )
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["missing_source"], [])
        self.assertEqual(calls, [frozenset({self.field, self.eq})])
        self.assertEqual(
            {chunk["declaration_id"] for chunk in result["chunks"] if "source_link" in chunk},
            {self.field, self.eq},
        )

    def test_lazy_source_links_reject_projection_identity_or_revision_mismatch(self):
        valid = self.load()
        for invalid in (
            replace(valid, artifact_identity="d" * 64),
            replace(valid, source_revision="e" * 40),
        ):
            with (
                self.subTest(invalid=invalid),
                self.assertRaisesRegex(
                    RepoSearchError,
                    "source links do not match projection identity and revision",
                ),
            ):
                context(
                    self.db,
                    self.parent,
                    depth=1,
                    token_budget=1000,
                    source_links_loader=lambda _missing_node_ids, invalid=invalid: invalid,
                )

    def test_budget_keeps_recovered_chunks_in_existing_omission_policy(self):
        result = context(self.db, self.parent, token_budget=6, source_links=self.load())
        self.assertEqual(result["missing_source"], [])
        self.assertEqual(
            {c["declaration_id"] for c in result["omitted_chunks"]},
            {self.field, self.eq},
        )
        self.assertTrue(
            all(c["reason"] == "TOKEN_BUDGET" for c in result["omitted_chunks"])
        )
        self.assertTrue(
            all(
                "source_link" in c and "text" not in c for c in result["omitted_chunks"]
            )
        )

    def test_opt_in_recovery_can_displace_later_ordinary_chunk_under_shared_budget(
        self,
    ):
        ordinary_id = "lean:Z.ordinary"
        ordinary_text = "theorem ordinary : True := by trivial\n"
        with sqlite3.connect(self.db) as conn:
            conn.execute(
                "INSERT INTO nodes VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (ordinary_id, "ordinary", "thm", "Z", None, None, None, self.rev),
            )
            conn.execute(
                "INSERT INTO edges VALUES (?, ?, ?, ?, ?)",
                (
                    self.parent,
                    ordinary_id,
                    "value_dependency",
                    EvidenceGrade.ELABORATED_VALUE_DEPENDENCY.value,
                    "example/tool@abc",
                ),
            )
            conn.execute(
                "INSERT INTO sources VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "src:Z.lean:1:1",
                    self.rev,
                    "Z.lean",
                    1,
                    1,
                    "ordinary",
                    ordinary_text,
                    digest(ordinary_text.encode()),
                ),
            )

        baseline = context(self.db, self.parent, token_budget=16)
        self.assertEqual(
            {chunk["declaration_id"] for chunk in baseline["chunks"]},
            {self.parent, ordinary_id},
        )

        recovered = context(
            self.db, self.parent, token_budget=16, source_links=self.load()
        )
        selected_ids = {chunk["declaration_id"] for chunk in recovered["chunks"]}
        omitted_ids = {chunk["declaration_id"] for chunk in recovered["omitted_chunks"]}
        self.assertIn(self.eq, selected_ids)
        self.assertNotIn(ordinary_id, selected_ids)
        self.assertIn(ordinary_id, omitted_ids)
        self.assertEqual(recovered["status"], "DEGRADED")

    def test_wrong_artifact_is_rejected(self):
        self.payload["artifact_identity"] = "d" * 64
        with self.assertRaisesRegex(
            RepoSearchError,
            "source links do not match projection identity and revision",
        ):
            context(self.db, self.parent, source_links=self.load())

    def test_wrong_owner_or_hash_or_parent_fails_closed(self):
        for idx, key, value, message in [
            (
                0,
                "module",
                "Other",
                "source link node identity, revision or owner mismatch",
            ),
            (0, "chunk_sha256", "d" * 64, "source link chunk provenance mismatch"),
            (1, "parent_id", self.field, "unsupported equation parent identity"),
        ]:
            with self.subTest(key=key):
                link = self.payload["links"][idx]
                original = link[key]
                link[key] = value
                try:
                    with self.assertRaisesRegex(RepoSearchError, message):
                        context(self.db, self.parent, source_links=self.load())
                finally:
                    link[key] = original

    def test_duplicate_link_and_unpinned_bytes_rejected(self):
        self.payload["links"].append(self.payload["links"][0])
        with self.assertRaisesRegex(RepoSearchError, "duplicate source link ID"):
            self.load()
        with self.assertRaisesRegex(
            RepoSearchError, "source link bytes do not match trusted pin"
        ):
            load_source_links(self.sidecar, expected_sha256="f" * 64)

    def test_unlisted_missing_node_stays_missing(self):
        self.payload["links"].pop()
        result = context(self.db, self.parent, source_links=self.load())
        self.assertEqual(
            [m["declaration_id"] for m in result["missing_source"]], [self.eq]
        )

    def test_stale_revision_is_rejected(self):
        self.payload["source_revision"] = "b" * 40
        with self.assertRaisesRegex(RepoSearchError, "identity and revision"):
            context(self.db, self.parent, source_links=self.load())

    def test_missing_chunk_is_rejected(self):
        self.payload["links"][0]["chunk_id"] = "src:absent"
        with self.assertRaisesRegex(RepoSearchError, "chunk not present"):
            context(self.db, self.parent, source_links=self.load())

    def test_tampered_text_with_unchanged_stored_hash_is_rejected(self):
        with sqlite3.connect(self.db) as conn:
            conn.execute(
                "UPDATE sources SET text = ? WHERE id = ?",
                ("changed source text", self.payload["links"][0]["chunk_id"]),
            )
        with self.assertRaisesRegex(RepoSearchError, "chunk content mismatch"):
            context(self.db, self.parent, source_links=self.load())

    def test_outside_chunk_range_is_rejected_even_with_valid_selection(self):
        link = self.payload["links"][0]
        span = {"start_line": 99, "start_column": 0, "end_line": 99, "end_column": 5}
        link["span"] = span
        link["selection"] = span
        with self.assertRaisesRegex(RepoSearchError, "range outside source chunk"):
            context(self.db, self.parent, source_links=self.load())

    def test_preexisting_binding_has_priority_over_link(self):
        before = context(self.db, self.parent)
        fake = {
            **self.payload["links"][0],
            "node_id": self.parent,
            "chunk_id": "src:absent",
        }
        self.payload["links"] = [fake]
        self.assertEqual(
            context(self.db, self.parent, source_links=self.load()), before
        )

    def test_duplicate_json_key_rejected_even_with_matching_digest(self):
        raw = b'{"schema":"first","schema":"second"}'
        self.sidecar.write_bytes(raw)
        with self.assertRaisesRegex(RepoSearchError, "duplicate JSON object key"):
            load_source_links(self.sidecar, expected_sha256=digest(raw))

    def test_pilot_sidecar_pins_and_receipt_binding(self):
        root = (
            Path(__file__).resolve().parents[1]
            / "producer/pilots/generated-source-links"
        )
        pins = {
            "mathlib-order": "4e024fe4a6e8b63116afa69d04ac5a9c23a81396b986e0ce38aa4cca1222d5fc",
            "veil": "893d13dd204329827b4a664efab3052c50790feb2760052a478ca762bff48319",
            "openai-matrix-exponent": "a8bf87119124817587fcdf05d8814c77297ccda290b8c11c747999050fca6410",
            "clrs-lean": "f407ad494a3fd4e86761ed0b7a29bcaa635bd968f865009fc4bfd939302db3c2",
        }
        for source_id, pin in pins.items():
            with self.subTest(source_id=source_id):
                links = load_source_links(
                    root / f"{source_id}.json", expected_sha256=pin
                )
                raw = (root / "evidence" / f"{source_id}.json").read_bytes()
                self.assertEqual(links.native_receipt_sha256, digest(raw))
                receipt = json.loads(raw)
                self.assertEqual(links.artifact_identity, receipt["artifact_identity"])
                self.assertEqual(links.source_revision, receipt["source_commit"])
                witnesses = {
                    w["node_id"]: w for w in receipt.get("witnesses", [receipt])
                }
                self.assertEqual({link.node_id for link in links.links}, set(witnesses))
                self.assertEqual(
                    {link.node_id: link.source_file_sha256 for link in links.links},
                    {
                        node_id: witness["source_file_sha256"]
                        for node_id, witness in witnesses.items()
                    },
                )

    def test_oversize_sidecar_is_rejected_even_when_digest_matches(self):
        raw = json.dumps(
            {
                "schema": "theseus.generated-source-links.v1",
                "artifact_identity": "a" * 64,
                "source_revision": "a" * 40,
                "native_receipt_sha256": "b" * 64,
                "links": [],
                "padding": "x" * (128 * 1024),
            }
        ).encode()
        self.sidecar.write_bytes(raw)
        with self.assertRaises(RepoSearchError) as raised:
            load_source_links(self.sidecar, expected_sha256=digest(raw))
        self.assertEqual(raised.exception.code, "BLOCKED_SOURCE_LINK_INTEGRITY")
        self.assertIn("exceeds size limit", str(raised.exception))

    def test_equation_link_rejects_missing_parent_node(self):
        self.load()
        with sqlite3.connect(self.db) as conn:
            conn.execute("DELETE FROM nodes WHERE id = ?", (self.parent,))
        with self.assertRaisesRegex(RepoSearchError, "equation parent mismatch"):
            context(self.db, self.eq, source_links=self.load())

    def test_equation_link_rejects_parent_with_wrong_revision_or_module(self):
        self.load()
        for column, value in (("source_commit", "b" * 40), ("module", "Other")):
            with self.subTest(column=column):
                with sqlite3.connect(self.db) as conn:
                    conn.execute(
                        f"UPDATE nodes SET {column} = ? WHERE id = ?",
                        (value, self.parent),
                    )
                try:
                    with self.assertRaisesRegex(
                        RepoSearchError, "equation parent mismatch"
                    ):
                        context(self.db, self.eq, source_links=self.load())
                finally:
                    with sqlite3.connect(self.db) as conn:
                        conn.execute(
                            f"UPDATE nodes SET {column} = ? WHERE id = ?",
                            (
                                self.rev if column == "source_commit" else "Pkg",
                                self.parent,
                            ),
                        )

    def test_query_fails_closed_when_equation_parent_resolves_to_another_chunk(self):
        self.load()
        with sqlite3.connect(self.db) as conn:
            parent_chunk = conn.execute(
                "SELECT * FROM sources WHERE id = ?", ("src:Pkg.lean:1:1",)
            ).fetchone()
            self.assertIsNotNone(parent_chunk)
            conn.execute(
                "INSERT INTO sources VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "src:Pkg.lean:1:1:alternate",
                    *parent_chunk[1:5],
                    "not_compute",
                    parent_chunk[6],
                    parent_chunk[7],
                ),
            )
        self.payload["links"][1]["chunk_id"] = "src:Pkg.lean:1:1:alternate"
        ordinary_only = context(self.db, self.parent)
        self.assertEqual(
            [chunk["declaration_id"] for chunk in ordinary_only["chunks"]],
            [self.parent],
        )
        with self.assertRaisesRegex(
            RepoSearchError, "equation parent chunk mismatch"
        ) as raised:
            context(self.db, self.parent, source_links=self.load())
        self.assertEqual(raised.exception.code, "BLOCKED_SOURCE_LINK_INTEGRITY")

    def test_cli_requires_sidecar_and_trusted_digest_together(self):
        cases = (
            ["--source-links", str(self.sidecar)],
            ["--source-links-sha256", "a" * 64],
        )
        for extra in cases:
            with self.subTest(extra=extra):
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    status = main(
                        ["context", "--db", str(self.db), "--name", self.parent, *extra]
                    )
                self.assertEqual(status, 2)
                payload = json.loads(stderr.getvalue())
                self.assertEqual(payload["status"], "BLOCKED")
                self.assertEqual(payload["code"], "BLOCKED_SOURCE_LINK_INTEGRITY")
                self.assertIn("must be supplied together", payload["message"])

    def test_archive_projection_rejects_git_source_links(self):
        archive = Path(self.tmp.name) / "archive"
        archive_db = Path(self.tmp.name) / "archive.sqlite"
        write_v2_archive_fixture(archive)
        manifest = load_artifact(archive)[0]
        build_projection(archive, archive_db)
        archive_payload = {
            "schema": "theseus.generated-source-links.v1",
            "artifact_identity": artifact_identity(manifest),
            "source_revision": ARCHIVE_SHA256,
            "native_receipt_sha256": "b" * 64,
            "links": [],
        }
        raw = json.dumps(archive_payload).encode()
        archive_sidecar = Path(self.tmp.name) / "archive-links.json"
        archive_sidecar.write_bytes(raw)
        archive_links = load_source_links(archive_sidecar, expected_sha256=digest(raw))
        with self.assertRaisesRegex(
            RepoSearchError,
            "source links do not match projection identity and revision",
        ):
            context(archive_db, "lean:Regular.Main.demo", source_links=archive_links)

    def test_link_rejects_source_path_mismatch(self):
        self.load()
        with sqlite3.connect(self.db) as conn:
            conn.execute(
                "UPDATE sources SET source_path = ? WHERE id = ?",
                ("Other.lean", "src:Pkg.lean:2:3"),
            )
        with self.assertRaisesRegex(
            RepoSearchError, "source link chunk provenance mismatch"
        ):
            context(self.db, self.parent, source_links=self.load())

    def test_link_rejects_chunk_revision_mismatch(self):
        self.load()
        with sqlite3.connect(self.db) as conn:
            conn.execute(
                "UPDATE sources SET source_commit = ? WHERE id = ?",
                ("b" * 40, "src:Pkg.lean:2:3"),
            )
        with self.assertRaisesRegex(
            RepoSearchError, "source link chunk provenance mismatch"
        ):
            context(self.db, self.parent, source_links=self.load())

    def test_link_cannot_replace_any_recorded_source_location(self):
        self.load()
        with sqlite3.connect(self.db) as conn:
            conn.execute(
                "UPDATE nodes SET source_path = ?, source_start_line = ?, source_end_line = ? WHERE id = ?",
                ("Other.lean", 99, 99, self.field),
            )
        with self.assertRaisesRegex(
            RepoSearchError, "source link cannot replace a recorded source location"
        ):
            context(self.db, self.parent, source_links=self.load())

    def test_parse_rejects_reversed_range(self):
        self.payload["links"][0]["span"] = {
            "start_line": 3,
            "start_column": 0,
            "end_line": 2,
            "end_column": 5,
        }
        with self.assertRaisesRegex(RepoSearchError, "reversed range"):
            self.load()

    def test_parse_rejects_selection_outside_span(self):
        self.payload["links"][0]["span"] = {
            "start_line": 2,
            "start_column": 0,
            "end_line": 2,
            "end_column": 4,
        }
        self.payload["links"][0]["selection"] = {
            "start_line": 2,
            "start_column": 0,
            "end_line": 2,
            "end_column": 5,
        }
        with self.assertRaisesRegex(RepoSearchError, "selection outside range"):
            self.load()

    def test_parse_rejects_zero_line(self):
        self.payload["links"][0]["span"] = {
            "start_line": 0,
            "start_column": 0,
            "end_line": 1,
            "end_column": 5,
        }
        with self.assertRaisesRegex(RepoSearchError, "invalid source coordinates"):
            self.load()

    def test_parse_rejects_negative_column(self):
        self.payload["links"][0]["span"] = {
            "start_line": 2,
            "start_column": -1,
            "end_line": 2,
            "end_column": 5,
        }
        with self.assertRaisesRegex(RepoSearchError, "invalid source coordinates"):
            self.load()

    def test_parse_rejects_unknown_relation(self):
        self.payload["links"][0]["relation"] = "inferred_by_name"
        with self.assertRaisesRegex(RepoSearchError, "unknown source relation"):
            self.load()

    def test_parse_rejects_direct_range_with_parent(self):
        self.payload["links"][0]["parent_id"] = self.parent
        with self.assertRaisesRegex(
            RepoSearchError, "direct range must not claim a parent"
        ):
            self.load()

    def test_parse_rejects_malformed_equation_parent_identity(self):
        self.payload["links"][1]["parent_id"] = "lean:Pkg.other"
        with self.assertRaisesRegex(
            RepoSearchError, "unsupported equation parent identity"
        ):
            self.load()

    def test_parse_rejects_non_lean_declaration_id(self):
        self.payload["links"][0]["node_id"] = "Pkg.Shape.mk"
        with self.assertRaisesRegex(RepoSearchError, "expected exact Lean ID"):
            self.load()

    def test_cli_success_path_returns_source_link_metadata(self):
        self.load()
        pin = digest(self.sidecar.read_bytes())
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; from theseus_repo_search.cli import main; raise SystemExit(main(sys.argv[1:]))",
                "context",
                "--db",
                str(self.db),
                "--name",
                self.parent,
                "--source-links",
                str(self.sidecar),
                "--source-links-sha256",
                pin,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["status"], "FOUND")
        chunks = {chunk["declaration_id"]: chunk for chunk in result["chunks"]}
        self.assertEqual(
            chunks[self.field]["source_link"]["relation"], "compiler_registered_range"
        )
        self.assertEqual(
            chunks[self.field]["source_link"]["source_file_sha256"], "c" * 64
        )
        self.assertEqual(
            chunks[self.field]["source_link"]["artifact_identity"],
            self.payload["artifact_identity"],
        )

    def test_source_file_digest_is_retained_as_receipt_provenance(self):
        result = context(self.db, self.parent, source_links=self.load())
        chunks = {chunk["declaration_id"]: chunk for chunk in result["chunks"]}
        self.assertEqual(
            chunks[self.field]["source_link"]["source_file_sha256"], "c" * 64
        )
