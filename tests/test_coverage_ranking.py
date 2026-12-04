import sqlite3
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from tests.test_multicorpus import _search_hit
from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.cli import _multicorpus_payload, build_parser
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.multicorpus import federate_search
from theseus_repo_search.turso_query import search_turso_catalog


def hit(row, text, **kwargs):
    return replace(_search_hit(declaration_id=None, source_row_id=row), text=text, **kwargs)


class CoverageRankingTests(unittest.TestCase):
    def test_exact_priority_and_coverage_before_limit(self):
        queries = (("a", lambda: [hit("a", "monotone")]),
                   ("b", lambda: [hit("b", "Monotone LipschitzWith")]),
                   ("c", lambda: [hit("c", "different", match_mode="exact", declaration_id="lean:C")]))
        result = federate_search(queries, (), catalog_sha256="d"*64, limit=2,
                                 coverage_query="Monotone LipschitzWith")
        self.assertEqual([x.candidate_id for x in result.hits], ["c::lean:C", "b::b"])

    def test_group_before_limit_preserves_all_occurrences_and_failures(self):
        a = hit("a", "monotone")
        b = hit("b", "Monotone LipschitzWith")
        c = replace(b, source_row_id="c", source_revision="other")
        def broken():
            raise sqlite3.OperationalError("unavailable")
        result = federate_search((("a",lambda:[a]),("b",lambda:[b]),("c",lambda:[c]),("d",broken)),
            (), catalog_sha256="d"*64, limit=1, grouped=True, coverage_query="monotone LipschitzWith")
        self.assertEqual(result.hits[0].hit,b)
        self.assertEqual([m.hit for m in result.groups[0]],[b,c])
        self.assertEqual(result.candidate_count,3)
        self.assertEqual(result.searched_corpora,3)
        self.assertEqual(result.unavailable_corpora[0].source_id,"d")

    def test_hint_and_phrase_matching_with_no_duplicate_term_boost(self):
        a = hit("a", "alpha alpha beta")
        b = hit("b", "gamma", declaration_hint="beta_gamma")
        result = federate_search((("a",lambda:[a]),("b",lambda:[b])), (),
            catalog_sha256="d"*64, limit=2, coverage_query="beta_gamma gamma gamma")
        self.assertEqual([x.hit for x in result.hits],[b,a])

    def test_repeated_query_word_cannot_outvote_two_distinct_words(self):
        a = hit("a", "alpha")
        b = hit("b", "beta gamma")
        result = federate_search((("a", lambda: [a]), ("b", lambda: [b])), (),
                                 catalog_sha256="d"*64, limit=1,
                                 coverage_query="Alpha alpha alpha beta gamma")
        self.assertEqual(result.hits[0].hit, b)

    def test_default_and_coverage_ties_keep_same_order(self):
        a = hit("a", "alpha", score=99.0)
        b = hit("b", "beta", score=-99.0)
        queries = (("b", lambda: [b]), ("a", lambda: [a]))
        baseline = federate_search(queries, (), catalog_sha256="d"*64, limit=2)
        coverage = federate_search(queries, (), catalog_sha256="d"*64, limit=2,
                                   coverage_query="alpha beta")
        self.assertEqual(coverage, baseline)
        self.assertEqual([x.hit for x in coverage.hits], [a, b])

    def test_unicode_casefold_applies_to_hint_and_text_symmetrically(self):
        a = hit("a", "straße", declaration_hint="groß")
        b = hit("b", "strasse")
        result = federate_search((("b", lambda: [b]), ("a", lambda: [a])), (),
                                 catalog_sha256="d"*64, limit=2,
                                 coverage_query="STRASSE GROSS")
        self.assertEqual([x.hit for x in result.hits], [a, b])

    def test_opt_in_budget_and_payload(self):
        catalog=AcceptedCatalog("theseus.repo-search.accepted-catalog.v1","example/repo",tuple(
            AcceptedCorpus(s,"tag","a","r","descriptor","a"*64,"b"*64) for s in ("a","b")))
        with patch("theseus_repo_search.turso_query._search_one",side_effect=[
            [hit("a","monotone")],[hit("b","monotone LipschitzWith")]]) as search:
            result=search_turso_catalog(catalog,Mock(),query="monotone LipschitzWith",limit=1,
                                        workers=1,grouped=True,ranking="coverage")
        self.assertEqual([c.kwargs["limit"] for c in search.call_args_list],[20,20])
        args=build_parser().parse_args(["query","search","monotone LipschitzWith","--limit","1","--grouped","--ranking","coverage"])
        payload=_multicorpus_payload(args,result,catalog=catalog)
        self.assertEqual(payload["ranking"]["candidate_limit_per_corpus"],20)
        self.assertEqual(payload["grouping"]["candidate_limit_per_corpus"],20)
        self.assertEqual(payload["hits"][0]["source_id"],"b")

    def test_reject_coverage_in_evidence_mode(self):
        with self.assertRaises(RepoSearchError):
            search_turso_catalog(Mock(),Mock(),query="x",mode="evidence",ranking="coverage")

    def test_default_budget_and_coverage_cap(self):
        catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "example/repo", (
            AcceptedCorpus("a", "tag", "a", "r", "descriptor", "a"*64, "b"*64),))
        for ranking, limit, grouped, expected in (
            ("local-rank", 5, False, 5),
            ("local-rank", 5, True, 15),
            ("coverage", 20, True, 50),
            ("coverage", 50, False, 50),
        ):
            with self.subTest(ranking=ranking, limit=limit, grouped=grouped):
                with patch("theseus_repo_search.turso_query._search_one", return_value=[]) as search:
                    result = search_turso_catalog(catalog, Mock(), query="x", limit=limit,
                                                  grouped=grouped, ranking=ranking)
                self.assertEqual(search.call_args.kwargs["limit"], expected)
                self.assertEqual(result.candidate_limit_per_corpus,
                                 expected if ranking == "coverage" else None)
                self.assertEqual(result.hits, ())

    def test_existing_read_only_reader_uses_coverage(self):
        import tempfile
        from pathlib import Path

        import test_retrieval

        from theseus_repo_search.turso_query import (
            ReadConnection,
            search_reader_catalog,
        )

        with tempfile.TemporaryDirectory() as d:
            db, _ = test_retrieval.RetrievalTests().build_db(Path(d))
            identity = "a"*64
            catalog = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "example/repo", (
                AcceptedCorpus("a", "tag", "a", "r", "descriptor", identity, "b"*64),))
            with sqlite3.connect(db) as local:
                local.execute("INSERT OR REPLACE INTO meta VALUES ('artifact_identity', ?)", (identity,))
                client = Mock()
                client.query_rows.side_effect = lambda _host, _token, sql, args: local.execute(sql, args).fetchall()
                reader = Mock(return_value=ReadConnection(client, "db.example", "read-only-fixture"))
                result = search_reader_catalog(catalog, reader, query="moment rank", limit=1, ranking="coverage", workers=1)
                self.assertEqual(result.ranking, "coverage")
                self.assertEqual(result.candidate_limit_per_corpus, 20)
                self.assertEqual(result.searched_corpora, 1)
                self.assertEqual(len(result.hits), 1)
                self.assertEqual(result.unavailable_corpora, ())
                with self.assertRaises(RepoSearchError):
                    search_reader_catalog(catalog, reader, query="moment", mode="evidence", ranking="coverage")
                reader.assert_called_once()
