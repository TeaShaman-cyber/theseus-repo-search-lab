import os
import subprocess
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from theseus_repo_search.model import Node, SourceChunk
from theseus_repo_search.sources import (
    _chunks_from_text,
    bind_node_sources,
    scan_lean_sources,
    scan_manifest_backed_lean_sources,
)

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "lean_src"


class LeanQuotedModuleSourcePathTests(unittest.TestCase):
    def test_marton_declaration_binds_to_unquoted_filesystem_name(self):
        module = "AnnalsChallenge.AnnalsOfMathematics.«2025-201-2-ConjectureOfMarton»"
        path = "AnnalsChallenge/AnnalsOfMathematics/2025-201-2-ConjectureOfMarton.lean"
        name = "theorem_1_2"
        body = "theorem theorem_1_2 : True := by sorry\n"
        node = Node.from_lean(
            full_name="ConjectureOfMarton.theorem_1_2",
            name=name,
            kind="thm",
            module=module,
            source_commit="a" * 40,
        )
        chunk = SourceChunk(
            id=f"src:{path}:1:1",
            source_commit="a" * 40,
            source_path=path,
            source_start_line=1,
            source_end_line=1,
            declaration_hint=name,
            text=body,
            content_sha256=sha256(body.encode()).hexdigest(),
        )
        result = bind_node_sources([node], [chunk])
        self.assertEqual(result[0].source_path, path)
        self.assertEqual(result[0].source_start_line, 1)


class SourceChunkTests(unittest.TestCase):
    def test_explicit_public_declarations_retain_boundaries(self):
        text = ("module\npublic import A\npublic section\n"
                "-- public theorem fake : True\n"
                "public theorem critical_line_of_comparison : True := by trivial\n"
                "@[inline] public noncomputable def helper := 1\n"
                "public lemma\n  real : True := by trivial\n"
                "publicity theorem bogus : False\n")
        chunks = _chunks_from_text("Fixture.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks],
                         ["critical_line_of_comparison", "helper", "real"])
        self.assertEqual([(c.source_start_line, c.source_end_line) for c in chunks],
                         [(4, 5), (6, 6), (7, 9)])

    def test_comment_leading_split_header_continuation(self):
        text = ("@[simp] theorem\n"
                "  /- name -/ real : True := by trivial\n"
                "/-- Last. -/\n"
                "theorem last : True := by trivial\n")
        chunks = _chunks_from_text("Fixture.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["real", "last"])
        self.assertEqual([(c.source_start_line, c.source_end_line) for c in chunks],
                         [(1, 2), (3, 4)])
        self.assertIn("real : True", chunks[0].text)

    def test_inline_comment_declaration_boundary(self):
        for prefix in ("", "@[inline] "):
            with self.subTest(prefix=prefix):
                text = (f"/- note -/ {prefix}def first := 1\n"
                        "/-- Second. -/\n"
                        "def second := 2\n")
                chunks = _chunks_from_text("Fixture.lean", text, source_revision="abc")
                self.assertEqual([c.declaration_hint for c in chunks], ["first", "second"])
                self.assertEqual([(c.source_start_line, c.source_end_line) for c in chunks],
                                 [(1, 1), (2, 3)])
                self.assertIn("def first", chunks[0].text)
                self.assertNotIn("def first", chunks[1].text)

    def test_inline_attribute_declaration_binds_exact_source(self):
        text = ("namespace Lentil\n"
                "/-- Safety closure. -/\n"
                "@[expose] def safetyClosure (P : Prop) : Prop := P\n"
                "theorem next : True := by trivial\n")
        chunks = _chunks_from_text("Safety.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["safetyClosure", "next"])
        self.assertEqual((chunks[0].source_start_line, chunks[0].source_end_line), (2, 3))
        self.assertIn("@[expose] def safetyClosure", chunks[0].text)
        self.assertEqual(chunks[0].content_sha256, sha256(chunks[0].text.encode()).hexdigest())
        node = Node.from_lean(full_name="Lentil.safetyClosure", name="safetyClosure",
                              kind="def", module="Safety", source_commit="abc")
        bound = bind_node_sources([node], chunks)[0]
        self.assertEqual(bound.source_path, "Safety.lean")
        self.assertEqual((bound.source_start_line, bound.source_end_line), (2, 3))

    def test_inline_attribute_multiline_header_and_masked_payloads(self):
        text = ("def marker := r##\"\n"
                "@[inline] def fake := 1\n"
                'end"##\n'
                "/- @[simp] theorem ghost : True := by trivial -/\n"
                "@[simp] theorem\n"
                "    real : True := by trivial\n"
                "theorem last : True := by trivial\n")
        chunks = _chunks_from_text("Fixture.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["marker", "real", "last"])
        self.assertEqual(chunks[1].source_end_line, 6)

    def test_multiline_theorem_name_binds_exact_source(self):
        text = ("namespace Fixture\n"
                "theorem first : True := by trivial\n"
                "theorem\n"
                "    long_named_witness : True := by trivial\n"
                "theorem last : True := by trivial\n")
        chunks = _chunks_from_text("Fixture.lean", text, source_revision="abc123")
        self.assertEqual([c.declaration_hint for c in chunks], ["first", "long_named_witness", "last"])
        self.assertEqual((chunks[1].source_start_line, chunks[1].source_end_line), (3, 4))
        node = Node.from_lean(full_name="Fixture.long_named_witness", name="long_named_witness",
                              kind="thm", module="Fixture", source_commit="abc123")
        self.assertEqual(bind_node_sources([node], chunks)[0].source_path, "Fixture.lean")

    def test_multiline_theorem_with_comment_does_not_capture_anonymous_instance(self):
        text = ("theorem -- comment\n"
                "    /- name below -/\n"
                "    real : True := by trivial\n"
                "instance\n"
                "    : Inhabited Nat := ⟨0⟩\n"
                "theorem last : True := by trivial\n")
        chunks = _chunks_from_text("Fixture.lean", text, source_revision="abc123")
        self.assertEqual([c.declaration_hint for c in chunks], ["real", "last"])

    def test_inconsistent_chunk_boundaries_cannot_silently_drop_declarations(self):
        text = "theorem first : True := by trivial\ntheorem second : True := by trivial\n"
        with patch("theseus_repo_search.sources._chunk_starts", return_value=[0]), self.assertRaises(ValueError):
            _chunks_from_text("Fixture.lean", text, source_revision="abc123")

    def test_extracts_declarations_with_exact_provenance_and_hash(self):
        chunks = scan_lean_sources(FIXTURE_ROOT, source_commit="abc123")
        self.assertEqual(len(chunks), 2)
        first = chunks[0]
        self.assertEqual(first.declaration_hint, "lemmaR_tight_two")
        self.assertEqual(first.source_path, "Zeta23/Tiny.lean")
        self.assertEqual((first.source_start_line, first.source_end_line), (2, 5))
        self.assertIn("rank trace tightness", first.text)
        self.assertEqual(first.content_sha256, sha256(first.text.encode()).hexdigest())
        self.assertEqual(first.source_commit, "abc123")

    def test_chunks_do_not_overlap_and_second_runs_to_eof(self):
        chunks = scan_lean_sources(FIXTURE_ROOT, source_commit="abc123")
        self.assertEqual(chunks[0].source_end_line + 1, chunks[1].source_start_line)
        self.assertEqual(chunks[1].declaration_hint, "N0star_lower_moment")
        self.assertEqual((chunks[1].source_start_line, chunks[1].source_end_line), (6, 11))
        self.assertIn("end Zeta23.Tiny", chunks[1].text)

    def test_chunk_ids_are_deterministic_and_sorted(self):
        chunks = scan_lean_sources(FIXTURE_ROOT, source_commit="abc123")
        self.assertEqual(
            [chunk.id for chunk in chunks],
            [
                "src:Zeta23/Tiny.lean:2:5",
                "src:Zeta23/Tiny.lean:6:11",
            ],
        )
        self.assertEqual(
            chunks,
            sorted(chunks, key=lambda chunk: (chunk.source_path, chunk.source_start_line, chunk.id)),
        )

    def test_theorem_shaped_lines_inside_block_comments_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "Commented.lean"
            path.write_text(
                "namespace Zeta23.Commented\n"
                "/-! STATEMENTS:\n"
                "  theorem fake_one : True\n"
                "  lemma fake_two : True\n"
                "-/\n"
                "theorem real_one : True := by trivial\n"
                "end Zeta23.Commented\n",
                encoding="utf-8",
            )
            chunks = scan_lean_sources(root, source_commit="abc123")
            self.assertEqual([chunk.declaration_hint for chunk in chunks], ["real_one"])

    def test_comment_delimiters_inside_strings_do_not_hide_following_declarations(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "Strings.lean"
            path.write_text(
                "def marker : String := \"/-\"\n"
                "theorem visible : True := by trivial\n",
                encoding="utf-8",
            )
            chunks = scan_lean_sources(root, source_commit="abc123")
            self.assertEqual(
                [chunk.declaration_hint for chunk in chunks],
                ["marker", "visible"],
            )

    def test_comment_delimiters_inside_line_comments_do_not_open_block_comments(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "LineComment.lean"
            path.write_text(
                "def marker : Nat := 0 -- /- not a block comment\n"
                "theorem visible : True := by trivial\n",
                encoding="utf-8",
            )
            chunks = scan_lean_sources(root, source_commit="abc123")
            self.assertEqual(
                [chunk.declaration_hint for chunk in chunks],
                ["marker", "visible"],
            )

    def test_nested_block_comments_still_hide_declaration_shaped_text(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "Nested.lean"
            path.write_text(
                "/- outer\n"
                "  /- theorem fake_nested : True -/\n"
                "  lemma fake_outer : True\n"
                "-/\n"
                "theorem visible : True := by trivial\n",
                encoding="utf-8",
            )
            chunks = scan_lean_sources(root, source_commit="abc123")
            self.assertEqual([chunk.declaration_hint for chunk in chunks], ["visible"])

    def test_declaration_after_closed_block_comment_on_same_line_is_scanned(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "CommentSuffix.lean"
            path.write_text(
                "/- doc -/ theorem visible : True := by trivial\n",
                encoding="utf-8",
            )
            chunks = scan_lean_sources(root, source_commit="abc123")
            self.assertEqual([chunk.declaration_hint for chunk in chunks], ["visible"])

    def test_declaration_after_multiline_block_comment_close_is_scanned(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "MultilineCommentSuffix.lean"
            path.write_text(
                "/- doc\n"
                "continued -/ theorem visible : True := by trivial\n",
                encoding="utf-8",
            )
            chunks = scan_lean_sources(root, source_commit="abc123")
            self.assertEqual([chunk.declaration_hint for chunk in chunks], ["visible"])

    def test_module_path_disambiguates_same_short_declaration_name(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "Zeta23").mkdir()
            (root / "Zeta23" / "A.lean").write_text(
                "theorem shared : True := by trivial\n", encoding="utf-8"
            )
            (root / "Zeta23" / "B.lean").write_text(
                "theorem shared : True := by trivial\n", encoding="utf-8"
            )
            chunks = scan_lean_sources(root, source_commit="abc123")
            node = Node.from_lean(
                full_name="Zeta23.A.shared",
                name="shared",
                kind="thm",
                module="Zeta23.A",
                source_commit="abc123",
            )
            bound = bind_node_sources([node], chunks)[0]
            self.assertEqual(bound.source_path, "Zeta23/A.lean")
            self.assertEqual((bound.source_start_line, bound.source_end_line), (1, 1))

    def test_lexical_chunks_preserve_unicode_identifier_suffixes(self):
        from theseus_repo_search.sources import _chunks_from_text

        chunks = _chunks_from_text(
            "Regular.lean",
            "def below : Nat := 0\ndef below₂ : Nat := 0\n",
            source_revision="a" * 64,
        )
        self.assertEqual(
            [chunk.declaration_hint for chunk in chunks],
            ["below", "below₂"],
        )

    def test_manifest_backed_scan_ignores_generated_unmanifested_lean(self):
        import json

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            authoritative = root / "Main.lean"
            authoritative_bytes = b"theorem authoritative : True := by trivial\n"
            authoritative.write_bytes(authoritative_bytes)
            generated = root / "Generated.lean"
            generated.write_text(
                "theorem generated : True := by trivial\n", encoding="utf-8"
            )
            member_manifest = root / "members.json"
            member_manifest.write_text(
                json.dumps(
                    {
                        "schema": "theseus.archive-member-manifest.v1",
                        "source": {
                            "kind": "archive",
                            "url": "https://example.invalid/source.zip",
                            "sha256": "a" * 64,
                            "format": "zip",
                            "subdir": ".",
                        },
                        "source_root_relative": ".",
                        "members": [
                            {
                                "path": "Main.lean",
                                "source_path": "Main.lean",
                                "sha256": sha256(authoritative_bytes).hexdigest(),
                            }
                        ],
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                )
                + "\n",
                encoding="utf-8",
            )

            self.assertEqual(
                {chunk.declaration_hint for chunk in scan_lean_sources(root, source_commit="a" * 64)},
                {"authoritative", "generated"},
            )
            chunks = scan_manifest_backed_lean_sources(
                root,
                source_revision="a" * 64,
                member_manifest_path=member_manifest,
            )
            self.assertEqual([chunk.declaration_hint for chunk in chunks], ["authoritative"])
            self.assertEqual([chunk.source_path for chunk in chunks], ["Main.lean"])
            self.assertTrue(all(chunk.source_revision == "a" * 64 for chunk in chunks))

    def test_manifest_backed_scan_rejects_member_changed_before_consumption(self):
        import json

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            authoritative = root / "Main.lean"
            original = b"theorem authoritative : True := by trivial\n"
            authoritative.write_bytes(original)
            member_manifest = root / "members.json"
            member_manifest.write_text(
                json.dumps(
                    {
                        "schema": "theseus.archive-member-manifest.v1",
                        "source": {
                            "kind": "archive",
                            "url": "https://example.invalid/source.zip",
                            "sha256": "a" * 64,
                            "format": "zip",
                            "subdir": ".",
                        },
                        "source_root_relative": ".",
                        "members": [
                            {
                                "path": "Main.lean",
                                "source_path": "Main.lean",
                                "sha256": sha256(original).hexdigest(),
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            authoritative.write_text(
                "theorem authoritative : False := by contradiction\n",
                encoding="utf-8",
            )

            from theseus_repo_search.errors import RepoSearchError

            with self.assertRaises(RepoSearchError) as caught:
                scan_manifest_backed_lean_sources(
                    root,
                    source_revision="a" * 64,
                    member_manifest_path=member_manifest,
                )
            self.assertEqual(caught.exception.code, "BLOCKED_SOURCE_MISMATCH")
            self.assertIn("Main.lean", str(caught.exception))

    def test_manifest_backed_scan_rejects_type_changed_source_at_consumption(self):
        import json

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            target = root / "Main.lean"
            data = b"theorem authoritative : True := by trivial\n"
            target.write_bytes(data)
            manifest_path = root / "members.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema": "theseus.archive-member-manifest.v1",
                        "source": {
                            "kind": "archive",
                            "url": "https://example.invalid/source.zip",
                            "sha256": "a" * 64,
                            "format": "zip",
                            "subdir": ".",
                        },
                        "source_root_relative": ".",
                        "members": [
                            {
                                "path": "Main.lean",
                                "source_path": "Main.lean",
                                "sha256": sha256(data).hexdigest(),
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            target.unlink()
            target.mkdir()
            from theseus_repo_search.errors import RepoSearchError

            with self.assertRaises(RepoSearchError) as caught:
                scan_manifest_backed_lean_sources(
                    root,
                    source_revision="a" * 64,
                    member_manifest_path=manifest_path,
                )
            self.assertEqual(caught.exception.code, "BLOCKED_SOURCE_MISMATCH")

    def test_manifest_backed_scan_rejects_ambiguous_decoded_keys(self):
        import json

        from theseus_repo_search.errors import RepoSearchError

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            data = b"theorem authoritative : True := by trivial\n"
            (root / "Main.lean").write_bytes(data)
            payload = {
                "schema": "theseus.archive-member-manifest.v1",
                "source": {
                    "kind": "archive", "url": "https://example.invalid/source.zip",
                    "sha256": "a" * 64, "format": "zip", "subdir": ".",
                },
                "source_root_relative": ".",
                "members": [{
                    "path": "Main.lean", "source_path": "Main.lean",
                    "sha256": sha256(data).hexdigest(),
                }],
            }
            raw = (r'{"\u0073chema":null,' + json.dumps(payload)[1:]).encode()
            manifest = root / "members.json"
            manifest.write_bytes(raw)
            with self.assertRaisesRegex(RepoSearchError, "duplicate JSON object key") as caught:
                scan_manifest_backed_lean_sources(
                    root, source_revision="a" * 64, member_manifest_path=manifest,
                    expected_manifest_sha256=sha256(raw).hexdigest(),
                )
            self.assertEqual(caught.exception.code, "BLOCKED_SOURCE_BINDING")

    def test_manifest_backed_scan_rejects_changed_member_manifest_bytes(self):
        import json

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            data = b"theorem authoritative : True := by trivial\n"
            (root / "Main.lean").write_bytes(data)
            manifest_path = root / "members.json"
            payload = {
                "schema": "theseus.archive-member-manifest.v1",
                "source": {
                    "kind": "archive",
                    "url": "https://example.invalid/source.zip",
                    "sha256": "a" * 64,
                    "format": "zip",
                    "subdir": ".",
                },
                "source_root_relative": ".",
                "members": [
                    {
                        "path": "Main.lean",
                        "source_path": "Main.lean",
                        "sha256": sha256(data).hexdigest(),
                    }
                ],
            }
            original = (
                json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"
            ).encode()
            manifest_path.write_bytes(original)
            expected = sha256(original).hexdigest()
            payload["members"].append(
                {
                    "path": "Generated.lean",
                    "source_path": "Generated.lean",
                    "sha256": "0" * 64,
                }
            )
            manifest_path.write_text(json.dumps(payload), encoding="utf-8")

            from theseus_repo_search.errors import RepoSearchError

            with self.assertRaises(RepoSearchError) as caught:
                scan_manifest_backed_lean_sources(
                    root,
                    source_revision="a" * 64,
                    member_manifest_path=manifest_path,
                    expected_manifest_sha256=expected,
                )
            self.assertEqual(caught.exception.code, "BLOCKED_SOURCE_MISMATCH")

    def test_manifest_backed_binding_accepts_qualified_declaration_hint_suffix(self):
        from theseus_repo_search.sources import bind_manifest_backed_node_sources

        text = "lemma AlmostDetSeq.det_prepend : True := by trivial\n"
        source = SourceChunk(
            id="src:Regular.lean:1:1",
            source_commit="a" * 64,
            source_path="Regular.lean",
            source_start_line=1,
            source_end_line=1,
            declaration_hint="AlmostDetSeq.det_prepend",
            text=text,
            content_sha256=sha256(text.encode()).hexdigest(),
        )
        node = Node.from_lean(
            full_name="DCR.AlmostDetSeq.det_prepend",
            name="det_prepend",
            kind="lemma",
            module="Regular",
            source_commit="a" * 64,
        )

        bound = bind_manifest_backed_node_sources([node], [source])
        self.assertEqual(bound[0].source_path, "Regular.lean")
        self.assertEqual(bound[0].source_start_line, 1)

    def test_manifest_backed_binding_rejects_ambiguous_suffix_matches(self):
        from theseus_repo_search.errors import RepoSearchError
        from theseus_repo_search.sources import bind_manifest_backed_node_sources

        chunks = [
            SourceChunk(
                id=f"src:Regular.lean:{line}:{line}",
                source_commit="a" * 64,
                source_path="Regular.lean",
                source_start_line=line,
                source_end_line=line,
                declaration_hint="det_prepend",
                text="lemma det_prepend : True := by trivial\n",
                content_sha256=sha256(b"lemma det_prepend : True := by trivial\n").hexdigest(),
            )
            for line in (1, 10)
        ]
        node = Node.from_lean(
            full_name="DCR.AlmostDetSeq.det_prepend",
            name="det_prepend",
            kind="lemma",
            module="Regular",
            source_commit="a" * 64,
        )

        with self.assertRaises(RepoSearchError) as caught:
            bind_manifest_backed_node_sources([node], chunks)
        self.assertEqual(caught.exception.code, "BLOCKED_SOURCE_MISMATCH")

    def test_manifest_backed_binding_accepts_immediate_enclosing_declaration(self):
        from theseus_repo_search.sources import bind_manifest_backed_node_sources

        text = (
            "structure Driver where\n"
            "  aleph0_le : True\n"
        )
        source = SourceChunk(
            id="src:Regular.lean:553:570",
            source_commit="a" * 64,
            source_path="Regular.lean",
            source_start_line=553,
            source_end_line=570,
            declaration_hint="Driver",
            text=text,
            content_sha256=sha256(text.encode()).hexdigest(),
        )
        node = Node.from_lean(
            full_name="DCR.Driver.aleph0_le",
            name="aleph0_le",
            kind="def",
            module="Regular",
            source_commit="a" * 64,
        )

        bound = bind_manifest_backed_node_sources([node], [source])
        self.assertEqual(bound[0].source_path, "Regular.lean")
        self.assertEqual(bound[0].source_start_line, 553)
        self.assertEqual(bound[0].source_end_line, 570)

    def test_manifest_backed_binding_does_not_use_non_immediate_ancestor(self):
        from theseus_repo_search.sources import bind_manifest_backed_node_sources

        text = "structure Outer where\n  marker : True\n"
        source = SourceChunk(
            id="src:Regular.lean:1:2",
            source_commit="a" * 64,
            source_path="Regular.lean",
            source_start_line=1,
            source_end_line=2,
            declaration_hint="Outer",
            text=text,
            content_sha256=sha256(text.encode()).hexdigest(),
        )
        node = Node.from_lean(
            full_name="DCR.Outer.Inner.field",
            name="field",
            kind="def",
            module="Regular",
            source_commit="a" * 64,
        )

        self.assertEqual(
            bind_manifest_backed_node_sources([node], [source]),
            [],
        )

    def test_manifest_backed_binding_drops_unwritten_immediate_member(self):
        from theseus_repo_search.sources import bind_manifest_backed_node_sources

        text = "structure Driver where\n  aleph0_le : True\n"
        source = SourceChunk(
            id="src:Regular.lean:1:2",
            source_commit="a" * 64,
            source_path="Regular.lean",
            source_start_line=1,
            source_end_line=2,
            declaration_hint="Driver",
            text=text,
            content_sha256=sha256(text.encode()).hexdigest(),
        )
        node = Node.from_lean(
            full_name="DCR.Driver.synthetic",
            name="synthetic",
            kind="def",
            module="Regular",
            source_commit="a" * 64,
        )
        self.assertEqual(bind_manifest_backed_node_sources([node], [source]), [])

    def test_manifest_backed_binding_drops_compiler_generated_descendant(self):
        from theseus_repo_search.sources import bind_manifest_backed_node_sources

        text = "structure Driver where\n  aleph0_le : True\n"
        source = SourceChunk(
            id="src:Regular.lean:1:2",
            source_commit="a" * 64,
            source_path="Regular.lean",
            source_start_line=1,
            source_end_line=2,
            declaration_hint="Driver",
            text=text,
            content_sha256=sha256(text.encode()).hexdigest(),
        )
        node = Node.from_lean(
            full_name="DCR.Driver.mk.inj",
            name="inj",
            kind="thm",
            module="Regular",
            source_commit="a" * 64,
        )
        self.assertEqual(bind_manifest_backed_node_sources([node], [source]), [])

    def test_manifest_backed_binding_rejects_unbacked_node_module(self):
        from theseus_repo_search.errors import RepoSearchError
        from theseus_repo_search.sources import bind_manifest_backed_node_sources

        text = "theorem authoritative : True := by trivial\n"
        source = SourceChunk(
            id="src:Main.lean:1:1",
            source_commit="a" * 64,
            source_path="Main.lean",
            source_start_line=1,
            source_end_line=1,
            declaration_hint="authoritative",
            text=text,
            content_sha256=sha256(text.encode()).hexdigest(),
        )
        generated = Node.from_lean(
            full_name="Generated.injected",
            name="injected",
            kind="thm",
            module="Generated",
            source_commit="a" * 64,
        )
        with self.assertRaises(RepoSearchError) as caught:
            bind_manifest_backed_node_sources([generated], [source])
        self.assertEqual(caught.exception.code, "BLOCKED_SOURCE_MISMATCH")
        self.assertIn("Generated.injected", str(caught.exception))

    def test_tracked_only_scan_excludes_lake_and_untracked_lean_files(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d) / "repo"
            source = repo / "zeta23"
            tracked = source / "Zeta23" / "Main.lean"
            tracked.parent.mkdir(parents=True)
            tracked.write_text("theorem tracked_decl : True := by trivial\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", repo], check=True)
            subprocess.run(["git", "-C", repo, "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", repo, "config", "user.name", "Repo Search Test"], check=True)
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-qm", "fixture"], check=True)
            generated = source / ".lake" / "packages" / "Fake" / "Fake.lean"
            generated.parent.mkdir(parents=True)
            generated.write_text("theorem generated_decl : True := by trivial\n", encoding="utf-8")
            untracked = source / "Zeta23" / "Scratch.lean"
            untracked.write_text("theorem scratch_decl : True := by trivial\n", encoding="utf-8")

            chunks = scan_lean_sources(source, source_commit="abc123", tracked_only=True)
            self.assertEqual([chunk.declaration_hint for chunk in chunks], ["tracked_decl"])
            self.assertEqual([chunk.source_path for chunk in chunks], ["Zeta23/Main.lean"])

    def test_tracked_only_scan_accepts_relative_source_root(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            repo = root / "repo"
            source = repo / "zeta23"
            tracked = source / "Zeta23" / "Main.lean"
            tracked.parent.mkdir(parents=True)
            tracked.write_text("theorem tracked_decl : True := by trivial\n", encoding="utf-8")
            subprocess.run(["git", "init", "-q", repo], check=True)
            subprocess.run(["git", "-C", repo, "config", "user.email", "test@example.invalid"], check=True)
            subprocess.run(["git", "-C", repo, "config", "user.name", "Repo Search Test"], check=True)
            subprocess.run(["git", "-C", repo, "add", "."], check=True)
            subprocess.run(["git", "-C", repo, "commit", "-qm", "fixture"], check=True)

            original_cwd = Path.cwd()
            try:
                os.chdir(root)
                chunks = scan_lean_sources(
                    Path("repo/zeta23"), source_commit="abc123", tracked_only=True
                )
            finally:
                os.chdir(original_cwd)

            self.assertEqual([chunk.declaration_hint for chunk in chunks], ["tracked_decl"])
            self.assertEqual([chunk.source_path for chunk in chunks], ["Zeta23/Main.lean"])


class QualifiedDeclarationBindingTests(unittest.TestCase):
    def test_qualified_source_name_matches_same_module_node(self):
        node = Node.from_lean(full_name="PNat.pow_add_pow_ne_pow", name="pow_add_pow_ne_pow",
                              kind="thm", module="FermatsLastTheorem", source_commit="abc123")
        chunks = _chunks_from_text("FermatsLastTheorem.lean",
                                   "theorem PNat.pow_add_pow_ne_pow : True := by trivial\n",
                                   source_revision="abc123")
        result = bind_node_sources([node], chunks)[0]
        self.assertEqual(result.source_path, "FermatsLastTheorem.lean")
        self.assertEqual(result.source_start_line, 1)

    def test_relative_qualified_declarations_under_namespaces_bind_exactly(self):
        text = (
            "namespace OAI\n"
            "namespace SignedMachine\n"
            "inductive Program.Reachable : Prop\n"
            "  | initial : Program.Reachable\n"
            "theorem Frame.tick_correct : True := by trivial\n"
            "end SignedMachine\n"
            "end OAI\n"
        )
        chunks = _chunks_from_text("M.lean", text, source_revision="abc123")
        nodes = [
            Node.from_lean(full_name=f"OAI.SignedMachine.{hint}",
                           name=hint.rsplit(".", 1)[1], kind=kind,
                           module="M", source_commit="abc123")
            for hint, kind in (("Program.Reachable", "inductive"), ("Frame.tick_correct", "thm"))
        ]
        self.assertEqual([c.declaration_hint for c in chunks],
                         [n.full_name for n in nodes])
        self.assertEqual([n.source_start_line for n in bind_node_sources(nodes, chunks)],
                         [3, 5])

    def test_combined_namespace_end_preserves_qualified_hints(self):
        text = ("namespace A.B\nnamespace C\n"
                "theorem D.x : True := by trivial\nend B.C\n"
                "theorem E.y : True := by trivial\nend A\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks],
                         ["A.B.C.D.x", "A.E.y"])

    def test_multiline_string_is_not_namespace_or_declaration_evidence(self):
        text = ('def marker : String := "line one\n'
                'namespace Fake\n'
                'theorem Ghost.x : True\n'
                '/- not a comment\n'
                'closing"\n'
                'namespace Real\n'
                'theorem D.x : True := by trivial\n'
                'end Real\n')
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks],
                         ["marker", "Real.D.x"])
        self.assertEqual(chunks[1].source_start_line, 7)

    def test_later_unsupported_scope_preserves_prior_unique_dotted_hint(self):
        text = ("namespace A\ntheorem B.x : True := by trivial\nend A\n"
                "namespace «odd name»\ntheorem D.y : True := by trivial\nend «odd name»\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["A.B.x", "D.y"])

    def test_later_unsupported_scope_does_not_resolve_prior_collisions(self):
        text = ("namespace A\ntheorem B.x : True := by trivial\nend A\n"
                "namespace «odd name»\ntheorem B.x : True := by trivial\nend «odd name»\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["B.x", "B.x"])

    def test_multiline_string_closing_quote_stays_in_its_own_chunk(self):
        for comment in ("-- comment", "/- comment -/"):
            with self.subTest(comment=comment):
                text = ('def marker : String := "line one\n'
                        f'closing" {comment}\n'
                        'theorem next : True := by trivial\n')
                chunks = _chunks_from_text("M.lean", text, source_revision="abc")
                self.assertEqual([c.declaration_hint for c in chunks], ["marker", "next"])
                self.assertEqual([c.source_start_line for c in chunks], [1, 3])
                self.assertEqual(chunks[0].source_end_line, 2)
                self.assertIn('closing"', chunks[0].text)

    def test_complete_collision_group_survives_later_unsupported_scope(self):
        text = ("namespace A\ntheorem x : True := by trivial\nend A\n"
                "namespace B\ntheorem x : True := by trivial\nend B\n"
                "namespace «later»\ntheorem y : True := by trivial\nend «later»\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["A.x", "B.x", "y"])

    def test_named_section_suffix_does_not_change_namespace(self):
        text = ("namespace Real\nsection A\nsection B\n"
                "theorem D.x : True := by trivial\nend A.B\n"
                "theorem D.y : True := by trivial\nend Real\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["Real.D.x", "Real.D.y"])

    def test_mixed_named_scope_suffix_and_dotted_section(self):
        text = ("namespace Real\nsection A.B\nnamespace C\n"
                "theorem D.x : True := by trivial\nend B.C\n"
                "theorem D.y : True := by trivial\nend A\nend Real\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["Real.C.D.x", "Real.D.y"])

    def test_raw_string_hash_delimiters_mask_fake_commands(self):
        for hashes in ("#", "##"):
            with self.subTest(hashes=hashes):
                text = (f'def marker : String := r{hashes}"line one\n'
                        'namespace Fake\n'
                        'unmatched ordinary quote " inside\n'
                        'theorem Ghost.x : True\n'
                        f'closing"{hashes} -- comment\n'
                        'namespace Real\n'
                        'theorem D.x : True := by trivial\n'
                        'end Real\n')
                chunks = _chunks_from_text("M.lean", text, source_revision="abc")
                self.assertEqual([c.declaration_hint for c in chunks], ["marker", "Real.D.x"])
                self.assertEqual(chunks[0].source_end_line, 6)

    def test_character_literal_does_not_open_multiline_string(self):
        text = ("def quote : Char := '\"'\n"
                "namespace Real\ntheorem D.x : True := by trivial\nend Real\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["quote", "Real.D.x"])

    def test_quoted_commands_are_not_scope_or_declaration_evidence(self):
        text = ("def quoted := `(command|\n"
                "namespace Fake\n"
                "theorem Ghost.x : True := by trivial)\n"
                "namespace Real\ntheorem D.x : True := by trivial\nend Real\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["quoted", "Real.D.x"])

    def test_escaped_identifier_quote_does_not_hide_later_declaration(self):
        text = ('def «a"b» := 1\n'
                'namespace Real\ntheorem D.x : True := by trivial\nend Real\n')
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertIn("Real.D.x", [c.declaration_hint for c in chunks])

    def test_interpolation_nested_string_masks_fake_namespace(self):
        text = ('def marker := s!"{"first\n'
                'namespace Fake\n'
                'theorem Ghost.x : True\n'
                'last"}"\n'
                'namespace Real\ntheorem D.x : True := by trivial\nend Real\n')
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["marker", "Real.D.x"])

    def test_interpolation_nested_braces_and_comment_do_not_close_outer(self):
        text = ('def marker := s!"{(fun x => {x}) /- } " -/\n'
                '  s!"{"first\nnamespace Fake\nlast"}"}"\n'
                'namespace Real\ntheorem D.x : True := by trivial\nend Real\n')
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks], ["marker", "Real.D.x"])

    def test_mismatched_end_does_not_guess_scope(self):
        text = ("namespace A.B\nnamespace C\n"
                "theorem D.x : True := by trivial\nend X.C\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual(chunks[0].declaration_hint, "D.x")

    def test_qualified_and_unqualified_competing_hints_are_ambiguous(self):
        node = Node.from_lean(full_name="PNat.pow_add_pow_ne_pow", name="pow_add_pow_ne_pow",
                              kind="thm", module="FermatsLastTheorem", source_commit="abc123")
        chunks = _chunks_from_text("FermatsLastTheorem.lean",
                                   "theorem PNat.pow_add_pow_ne_pow : True := by trivial\n"
                                   "theorem pow_add_pow_ne_pow : True := by trivial\n",
                                   source_revision="abc123")
        self.assertIsNone(bind_node_sources([node], chunks)[0].source_path)

    def test_unrelated_qualified_hint_does_not_bind(self):
        node = Node.from_lean(full_name="PNat.pow_add_pow_ne_pow", name="pow_add_pow_ne_pow",
                              kind="thm", module="FermatsLastTheorem", source_commit="abc123")
        chunks = _chunks_from_text("FermatsLastTheorem.lean",
                                   "theorem Other.pow_add_pow_ne_pow : True := by trivial\n",
                                   source_revision="abc123")
        self.assertIsNone(bind_node_sources([node], chunks)[0].source_path)


class NamespaceCollisionTests(unittest.TestCase):
    def test_same_short_name_in_distinct_namespaces_binds_each_exact_location(self):
        text = ("@[expose] public section\n"
                "namespace WeierstrassCurve.Affine\n"
                "namespace NumberField\n"
                "theorem weakBSD : True := by trivial\n"
                "end NumberField\n"
                "namespace Rat\n"
                "section Named\n"
                "theorem weakBSD : True := by trivial\n"
                "end Named\n"
                "end Rat\n"
                "end WeierstrassCurve.Affine\n")
        chunks = _chunks_from_text("BSD.lean", text, source_revision="abc")
        nodes = [Node.from_lean(full_name=f"WeierstrassCurve.Affine.{ns}.weakBSD",
                                name="weakBSD", kind="thm", module="BSD",
                                source_commit="abc") for ns in ("NumberField", "Rat")]
        bound = bind_node_sources(nodes, chunks)
        self.assertEqual([c.declaration_hint for c in chunks],
                         [n.full_name for n in nodes])
        self.assertEqual([n.source_start_line for n in bound], [4, 8])

    def test_scope_commands_inside_comments_do_not_change_binding(self):
        text = ("namespace riemannZeta\n"
                "/- namespace Incorrect -/\n"
                "theorem simple_prop_two_thirds : True := by trivial\n"
                "end riemannZeta\n"
                "namespace DirichletCharacter\n"
                "theorem simple_prop_two_thirds : True := by trivial\n"
                "end DirichletCharacter\n")
        chunks = _chunks_from_text("Zeros.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks],
                         ["riemannZeta.simple_prop_two_thirds",
                          "DirichletCharacter.simple_prop_two_thirds"])

    def test_unsupported_scope_fails_closed_for_collisions(self):
        text = ("namespace «odd name»\n"
                "theorem shared : True := by trivial\n"
                "end «odd name»\n"
                "namespace B\n"
                "theorem shared : True := by trivial\n"
                "end B\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        n = Node.from_lean(full_name="B.shared",name="shared",kind="thm",
                           module="M",source_commit="abc")
        self.assertIsNone(bind_node_sources([n],chunks)[0].source_path)

    def test_root_and_namespace_collision_with_both_graph_nodes(self):
        from theseus_repo_search.sources import bind_manifest_backed_node_sources

        text = ("theorem shared : True := by trivial\n"
                "namespace A\n"
                "theorem shared : True := by trivial\n"
                "end A\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        nodes = [Node.from_lean(full_name=name, name="shared", kind="thm",
                                module="M", source_commit="abc")
                 for name in ("shared", "A.shared")]
        for binder in (bind_node_sources, bind_manifest_backed_node_sources):
            with self.subTest(binder=binder.__name__):
                bound = binder(nodes, chunks)
                self.assertEqual([n.source_start_line for n in bound], [1, 3])

    def test_indented_scopes_and_mutual_end_do_not_lose_namespace(self):
        text = ("namespace A\n"
                "  mutual\n"
                "    def helper : Nat := 0\n"
                "  end\n"
                "  theorem shared : True := by trivial\n"
                "end A\n"
                "  namespace B\n"
                "  theorem shared : True := by trivial\n"
                "  end B\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks],
                         ["helper", "A.shared", "B.shared"])

    def test_root_helpers_is_an_ordinary_namespace(self):
        text = ("namespace _root_helpers\n"
                "theorem shared : True := by trivial\n"
                "end _root_helpers\n"
                "namespace B\n"
                "theorem shared : True := by trivial\n"
                "end B\n")
        chunks = _chunks_from_text("M.lean", text, source_revision="abc")
        self.assertEqual([c.declaration_hint for c in chunks],
                         ["_root_helpers.shared", "B.shared"])
