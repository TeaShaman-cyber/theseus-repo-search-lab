import copy
import unittest

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.helper_evidence_packet import (
    assemble_packet,
    expand_packet,
    packet_bytes,
)


class EvidencePacketTests(unittest.TestCase):
    def setUp(self):
        identity = {"source_id": "a", "artifact_identity": "a"*64, "catalog_sha256": "b"*64,
                    "source_revision": "c"*40, "target_id": "lean:T", "dependency_boundary": "internal_only",
                    "scope_root_modules": ["Example"], "evidence_boundary": "ELABORATED_DEPENDENCY"}
        edge = {"source_id": "lean:A", "target_id": "lean:T", "relation": "value_dependency",
                "evidence_grade": "ELABORATED_VALUE_DEPENDENCY", "producer": "fixture", "depth": 1}
        self.rank = {**identity, "schema": "theseus.repo-search.rank-branches.v1", "status": "FOUND",
                     "ranked": [{"candidate_id": "lean:A", "distance": 1, "path": [edge]},
                                {"candidate_id": "lean:B", "distance": 2,
                                 "path": [{**edge, "source_id": "lean:B", "target_id": "lean:A", "depth": 2}, edge]}],
                     "unwitnessed": ["lean:X"], "complete_within_scope": True,
                     "bounds": {"depth": 3, "max_edges": 200}}
        self.context = {**identity, "status": "FOUND", "query": "lean:T",
                        "chunks": [{"declaration_id": "lean:T", "text": "∀ x, x = x"}],
                        "omitted_chunks": [], "missing_source": [], "graph_edges": [],
                        "estimated_tokens": 3, "complete_within_scope": True}

    def pack(self, **kwargs):
        return assemble_packet(self.rank, self.context, source_token_budget=4000,
                               **({"max_bytes": 32768} | kwargs))

    def test_ep01_rejects_conflicting_identity(self):
        for field in ("source_id", "artifact_identity", "catalog_sha256", "target_id", "source_revision"):
            with self.subTest(field=field):
                old = self.context[field]
                self.context[field] = "wrong"
                with self.assertRaises(RepoSearchError):
                    self.pack()
                self.context[field] = old

    def test_ep01_preserves_independent_degraded_status(self):
        self.context.update(status="DEGRADED", chunks=[], estimated_tokens=0,
                            omitted_chunks=[{"declaration_id": "lean:T", "reason": "TOKEN_BUDGET"}])
        packet = self.pack()
        self.assertEqual(packet["status"], "DEGRADED")
        self.assertEqual(expand_packet(packet), (self.rank, self.context))

    def test_ep02_exact_roundtrip_and_shared_edges(self):
        packet = self.pack()
        self.assertEqual(expand_packet(packet), (self.rank, self.context))
        self.assertEqual(len(packet["edges"]), 2)
        self.assertEqual([r["path"] for r in packet["ranking"]["ranked"]], [[0], [1, 0]])
        self.assertNotIn("artifact_identity", packet["context"])
        self.assertEqual(packet["shared"]["artifact_identity"], "a"*64)

    def test_ep02_different_edge_provenance_is_not_deduplicated(self):
        self.rank["ranked"][1]["path"][1] = {**self.rank["ranked"][1]["path"][1], "producer": "other"}
        packet = self.pack()
        self.assertEqual(len(packet["edges"]), 3)
        self.assertEqual(expand_packet(packet), (self.rank, self.context))

    def test_ep02_rejects_bad_references(self):
        original = self.pack()
        for index in (-1, 2, True, "0"):
            packet = copy.deepcopy(original)
            packet["ranking"]["ranked"][0]["path"] = [index]
            with self.subTest(index=index), self.assertRaises(RepoSearchError):
                expand_packet(packet)
        packet = copy.deepcopy(original)
        packet["edges"].append(copy.deepcopy(packet["edges"][0]))
        with self.assertRaises(RepoSearchError):
            expand_packet(packet)
        packet = copy.deepcopy(original)
        packet["ranking"]["artifact_identity"] = "wrong"
        with self.assertRaises(RepoSearchError):
            expand_packet(packet)

    def test_ep03_invalid_bounds_and_estimates(self):
        for bound in (0, 262145, True):
            with self.subTest(bound=bound), self.assertRaises(RepoSearchError):
                self.pack(max_bytes=bound)
        self.context["estimated_tokens"] = 4001
        with self.assertRaises(RepoSearchError):
            self.pack()

    def test_ep03_byte_budget_exact(self):
        packet = self.pack(max_bytes=9999)
        size = len(packet_bytes(packet))
        # Both bounds have the same decimal width.
        self.assertEqual(len(packet_bytes(self.pack(max_bytes=size))), size)
        with self.assertRaisesRegex(RepoSearchError, "byte budget"):
            self.pack(max_bytes=size-1)
