"""Finite reference model, independent of the pilot's control flow."""
import itertools
import sys
import unittest
from pathlib import Path

from theseus_repo_search.cli import build_parser

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research/discovery-orchestration"))
try:
    from discovery_orchestration import discover
finally:
    sys.path.pop(0)


def hit(root):
    return {"source_id": "c", "candidate_id": "c::" + (root or "row"),
            "declaration_id": root, "artifact_identity": "a", "source_commit": "r"}


class DiscoveryModel(unittest.TestCase):
    def test_finite_outcomes(self):
        # The table defines externally observable outcomes, not implementation steps.
        for seeds, graph_status, context_state, budget in itertools.product(
                ("none", "lexical", "one", "two"), ("FOUND", "DEGRADED", "UNAVAILABLE"),
                ("FOUND", "DEGRADED", "UNAVAILABLE", "WRONG_IDENTITY"), (1, 2)):
            roots = {"none": [], "lexical": [None], "one": ["lean:A"],
                     "two": ["lean:A", "lean:B"]}[seeds]
            hits = [hit(root) for root in roots]
            g = {"status": "UNKNOWN" if not hits else
                 ("CANDIDATE" if graph_status == "FOUND" else "DEGRADED"),
                 "graph_status": graph_status if hits else "NOT_RUN",
                 "catalog_sha256": "cat", "hits": hits}
            calls = []

            def run(*args, calls=calls, g=g, context_state=context_state):
                calls.append(args)
                if args[0] == "graph-search":
                    return g
                return {"status": context_state if context_state != "WRONG_IDENTITY" else "FOUND",
                        "source_id": "c", "artifact_identity": "wrong" if context_state == "WRONG_IDENTITY" else "a",
                        "catalog_sha256": "cat", "source_revision": "r", "target_id": args[2]}

            with self.subTest(seeds=seeds, graph=graph_status, context=context_state, budget=budget):
                result = discover(run, "q", context_limit=budget)
                exact = [r for r in roots if r is not None]
                selected = exact[:budget]
                self.assertEqual([x[2] for x in calls[1:]], selected)
                self.assertEqual(result["discovery"], g)
                expected = "UNKNOWN" if not hits else (
                    "CANDIDATE" if graph_status == "FOUND" and context_state == "FOUND"
                    and bool(exact) and len(selected) == len(exact) else "DEGRADED")
                self.assertEqual(result["status"], expected)
                self.assertEqual(len(result["contexts"]), len(selected))
                self.assertEqual(result["omitted_exact"], [{"source_id": "c", "root": r} for r in exact[budget:]])
                for row in result["contexts"]:
                    if context_state == "WRONG_IDENTITY":
                        self.assertEqual(row["status"], "BLOCKED_IDENTITY")
                        self.assertNotIn("evidence", row)
                    elif context_state == "UNAVAILABLE":
                        self.assertEqual(row["status"], "UNAVAILABLE")
                    else:
                        self.assertEqual(row["evidence"]["status"], context_state)

    def test_unavailable_discovery_is_not_no_signal(self):
        def run(*args):
            self.assertEqual(args[0], "graph-search")
            return {"status": "UNAVAILABLE", "code": "UNAVAILABLE_TEST"}
        result = discover(run, "q", context_limit=1)
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(result["contexts"], [])

    def test_same_root_distinct_corpora_and_catalog_drift(self):
        hits = [hit("lean:A"), {**hit("lean:A"), "source_id": "d", "candidate_id": "d::lean:A"}]
        calls = []

        def run(*args):
            calls.append(args)
            if args[0] == "graph-search":
                return {"status": "DEGRADED", "graph_status": "FOUND",
                        "catalog_sha256": "cat", "hits": hits}
            return {"status": "FOUND", "source_id": args[1], "artifact_identity": "a",
                    "catalog_sha256": "changed", "source_revision": "r", "target_id": args[2]}

        result = discover(run, "q", context_limit=1)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["contexts"][0]["status"], "BLOCKED_IDENTITY")
        self.assertEqual(result["omitted_exact"], [{"source_id": "d", "root": "lean:A"}])
        self.assertEqual(result["status"], "DEGRADED")

    def test_evidence_mode_is_explicit_and_never_relaxes_to_discovery(self):
        calls = []

        def run(*args):
            calls.append(args)
            return {"status": "UNKNOWN", "graph_status": "NOT_RUN", "hits": []}

        result = discover(run, "edit distance", mode="evidence")
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(calls, [("graph-search", "--limit", "5", "--depth", "2",
                                  "--mode", "evidence", "--", "edit distance")])
        with self.assertRaises(ValueError):
            discover(run, "q", mode="invalid")
        self.assertEqual(len(calls), 1)

    def test_option_like_text_reaches_real_child_parser_unchanged(self):
        for query in ("-x", "--foo", "--help", "--", "ordinary text"):
            with self.subTest(query=query):
                def run(*args, expected=query):
                    parsed = build_parser().parse_args(["query", *args])
                    self.assertEqual(parsed.query, expected)
                    self.assertEqual(parsed.source_id, "clrs-lean")
                    self.assertEqual(parsed.mode, "evidence")
                    self.assertEqual(parsed.limit, 5)
                    self.assertEqual(parsed.depth, 2)
                    return {"status": "UNKNOWN", "hits": []}
                self.assertEqual(discover(run, query, source="clrs-lean",
                                          mode="evidence")["status"], "UNKNOWN")

    def test_invalid_budget_before_call(self):
        for limit in (0, 3):
            with self.assertRaises(ValueError):
                discover(lambda *a: self.fail("unexpected call"), "q", context_limit=limit)


if __name__ == "__main__":
    unittest.main()
