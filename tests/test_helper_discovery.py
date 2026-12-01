"""Finite reference and identity controls for native discovery (#265)."""
import itertools
import unittest

from theseus_repo_search.accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
    accepted_catalog_sha256,
)
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.helper_discovery import (
    compose_discovery,
    validate_discovery_limit,
)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "example/repo", (
            AcceptedCorpus("a", "tag", "asset", "receipt", "descriptor", "a"*64, "b"*64),
            AcceptedCorpus("b", "tag2", "asset2", "receipt2", "descriptor2", "c"*64, "d"*64),
        ))
        self.digest = accepted_catalog_sha256(self.catalog)

    def hit(self, root, source="a"):
        return {"source_id": source, "declaration_id": root, "candidate_id": f"{source}::{root}",
                "source_commit": "revision", "artifact_identity": "a"*64 if source == "a" else "c"*64}

    def initial(self, hits, status="CANDIDATE", graph="FOUND"):
        return {"status": status, "catalog_sha256": self.digest, "graph_status": graph, "hits": hits}

    def context(self, source, root, status="FOUND"):
        return {"status": status, "source_id": source, "target_id": root,
                "catalog_sha256": self.digest, "source_revision": "revision",
                "artifact_identity": "a"*64 if source == "a" else "c"*64}

    def test_nd01_finite_order_and_budget(self):
        cases = [
            ([], [], 0),
            ([self.hit(None)], [], 1),
            ([self.hit("lean:A")], [("a", "lean:A")], 0),
            ([self.hit("lean:A"), self.hit("lean:A"), self.hit("lean:A", "b"), self.hit("lean:B")],
             [("a", "lean:A"), ("b", "lean:A"), ("a", "lean:B")], 0),
            ([self.hit(None), self.hit("lean:B")], [("a", "lean:B")], 1),
        ]
        for (hits, pairs, unbound), limit, graph, context_status, lexical_partial in itertools.product(
                cases, (1, 2), ("FOUND", "DEGRADED", "UNAVAILABLE"),
                ("FOUND", "DEGRADED", "UNKNOWN", "UNAVAILABLE"), (False, True)):
            initial = self.initial(hits, "DEGRADED" if lexical_partial or (hits and graph != "FOUND")
                                   else "CANDIDATE" if hits else "UNKNOWN", graph if hits else "NOT_RUN")
            calls = []

            def read(source, root, calls=calls, status=context_status):
                calls.append((source, root))
                return self.context(source, root, status)

            result = compose_discovery(self.catalog, initial, read, context_limit=limit)
            self.assertEqual(calls, pairs[:limit])
            self.assertEqual(result["discovery"], initial)
            self.assertEqual(result["unbound_hits"], unbound)
            self.assertEqual(result["omitted_exact"], [
                {"source_id": s, "root": r} for s, r in pairs[limit:]])
            expected = initial["status"] if not hits else (
                "CANDIDATE" if (not lexical_partial and graph == "FOUND" and context_status == "FOUND"
                                and pairs and not unbound and len(pairs) <= limit) else "DEGRADED")
            self.assertEqual(result["status"], expected)

    def test_nd01_invalid_limit(self):
        for limit in (0, 3, True, 1.5):
            with self.subTest(limit=limit), self.assertRaises(RepoSearchError):
                validate_discovery_limit(limit)

    def test_nd02_wrong_identity_refused(self):
        hit = self.hit("lean:A")
        for key in ("source_id", "target_id", "catalog_sha256", "artifact_identity", "source_revision"):
            def read(source, root, key=key):
                return {**self.context(source, root), key: "wrong"}
            result = compose_discovery(self.catalog, self.initial([hit]), read)
            self.assertEqual(result["status"], "DEGRADED")
            self.assertEqual(result["contexts"][0]["status"], "BLOCKED_IDENTITY")
            self.assertNotIn("evidence", result["contexts"][0])
        for key in ("candidate_id", "artifact_identity", "source_commit", "source_id", "declaration_id"):
            result = compose_discovery(self.catalog, self.initial([{**hit, key: "wrong"}]) if key != "source_commit"
                                       else self.initial([{**hit, key: None}]), lambda *_: self.fail("unexpected call"))
            self.assertEqual(result["status"], "DEGRADED")
            self.assertEqual(result["unbound_hits"], 1)
        initial = {**self.initial([hit]), "catalog_sha256": "wrong"}
        result = compose_discovery(self.catalog, initial, lambda *_: self.fail("unexpected call"))
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["discovery"], initial)

    def test_nd02_individual_failures_preserved(self):
        hits = [self.hit("lean:A"), self.hit("lean:B")]
        for status in ("UNAVAILABLE", "BLOCKED", "ERROR", "DEGRADED"):
            failure = {"status": status, "code": status+"_TEST", "message": "test"}
            result = compose_discovery(self.catalog, self.initial(hits),
                                       lambda s, r, failure=failure: failure if r == "lean:A" else self.context(s, r))
            self.assertEqual(result["status"], "DEGRADED")
            self.assertEqual(result["contexts"][0]["failure"], failure)
            self.assertEqual(result["contexts"][1]["evidence"], self.context("a", "lean:B"))

    def test_nd02_unavailable_is_not_no_signal(self):
        for status in ("UNKNOWN", "DEGRADED", "UNAVAILABLE"):
            initial = self.initial([], status, "NOT_RUN")
            result = compose_discovery(self.catalog, initial, lambda *_: self.fail("unexpected call"))
            self.assertEqual(result["status"], status)

    def test_nd02_archive_revision_binding(self):
        hit = self.hit("lean:A")
        hit["source_revision"] = hit.pop("source_commit")
        result = compose_discovery(self.catalog, self.initial([hit]), self.context)
        self.assertEqual(result["status"], "CANDIDATE")
        self.assertEqual(result["contexts"][0]["evidence"], self.context("a", "lean:A"))
