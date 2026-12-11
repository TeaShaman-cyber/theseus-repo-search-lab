import unittest

from theseus_repo_search.overlap import Occurrence, overlap_groups, suppression_reason


def occ(corpus, name, kind="thm", parent=None, path=None):
    return Occurrence(corpus, corpus+"-artifact", "lean:"+name, kind, parent, path)


class OverlapTests(unittest.TestCase):
    def test_generated_theorems_filtered_before_limit(self):
        rows = [
            occ("a", "A.mk.injEq", parent="ctor"), occ("b", "B.mk.injEq", parent="ctor"),
            occ("a", "A.mono"), occ("b", "B.mono"),
            occ("a", "A.rec", "rec"), occ("b", "B.rec", "rec"),
        ]
        result = overlap_groups(rows, limit=1)
        self.assertEqual(result["raw_shared_names"], 3)
        self.assertEqual(result["shared_names"], 1)
        self.assertEqual(result["groups"][0]["name"], "mono")
        self.assertEqual(result["suppressed"], {"generated_lean_theorem": 2, "non_theorem": 2})
        self.assertEqual(overlap_groups(rows, raw=True)["shared_names"], 3)

    def test_same_name_not_enough_to_suppress(self):
        for row in (occ("a", "A.inj"), occ("a", "A.inj", parent="def"),
                    occ("a", "A.inj", parent="ctor", path="Math.lean"),
                    occ("a", "A.mono", parent="inductive")):
            self.assertIsNone(suppression_reason(row))

    def test_same_corpus_duplicates_not_cross_corpus(self):
        self.assertEqual(overlap_groups([occ("a","A.mono"),occ("a","B.mono")])["shared_names"],0)

    def test_occurrence_limit_preserves_total_and_marks_truncation(self):
        result = overlap_groups([occ("a","A.mono"),occ("b","B.mono"),occ("b","C.mono")], occurrence_limit=1)
        group = result["groups"][0]
        self.assertEqual(group["occurrence_count"],3)
        self.assertEqual(group["corpora"],["a","b"])
        self.assertTrue(group["truncated"])
        self.assertEqual(len(group["occurrences"]),1)

    def test_uncorroborated_generated_name_is_flagged_not_removed(self):
        rows = [occ("a", "A.congr_simp"), occ("b", "B.congr_simp")]
        result = overlap_groups(rows)
        self.assertEqual(result["shared_names"], 1)
        self.assertTrue(result["groups"][0]["possible_generated_name"])

    def test_reader_scan_keeps_healthy_results_and_rejects_bad_pages(self):
        from contextlib import nullcontext
        from unittest.mock import Mock

        from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
        from theseus_repo_search.overlap import scan_catalog_overlap

        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "owner/repo", tuple(
            AcceptedCorpus(name, "tag", "asset", "receipt", "descriptor", "a"*64, "b"*64)
            for name in ("healthy", "oversize", "short", "duplicate")))
        rows = [("lean:A.mono", "thm", None, "A.lean")]
        def open_reader(item):
            counts = {"healthy": 1, "oversize": 100001, "short": 2, "duplicate": 2}
            db = Mock()
            db.execute.side_effect = [
                Mock(**{"fetchone.return_value": (counts[item.source_id],)}),
                Mock(**{"fetchall.return_value": rows * (2 if item.source_id == "duplicate" else 1)}),
            ]
            return nullcontext(db)
        result = scan_catalog_overlap(catalog, open_reader, backend="postgres")
        self.assertEqual(result["status"], "DEGRADED")
        self.assertEqual(result["searched_sources"], ["healthy"])
        self.assertEqual(result["scanned_nodes"], 1)
        self.assertEqual({r["source_id"]:r["code"] for r in result["unavailable"]},
                         {"oversize":"BLOCKED_QUERY_BOUNDS", "short":"DEGRADED_OVERLAP_SCAN",
                          "duplicate":"DEGRADED_OVERLAP_SCAN"})

    def test_scan_preserves_pressure_reason_only_when_present(self):
        from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
        from theseus_repo_search.errors import RepoSearchError
        from theseus_repo_search.overlap import scan_catalog_overlap

        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "owner/repo", tuple(
            AcceptedCorpus(name, "tag", "asset", "receipt", "descriptor", "a"*64, "b"*64)
            for name in ("restricted", "other")))
        def open_reader(item):
            kind = "SHARD_PRESSURE_SCOPED_ONLY" if item.source_id == "restricted" else None
            raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "not read", transport_class=kind)
        result = scan_catalog_overlap(catalog, open_reader, backend="postgres")
        self.assertEqual(result["status"], "UNAVAILABLE")
        self.assertEqual(result["searched_corpora"], 0)
        self.assertEqual(result["unavailable"][0]["transport_class"], "SHARD_PRESSURE_SCOPED_ONLY")
        self.assertNotIn("transport_class", result["unavailable"][1])
