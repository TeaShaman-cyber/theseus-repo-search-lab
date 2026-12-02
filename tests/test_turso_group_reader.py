"""Direct data-plane contract; no real credentials or writes."""
import io
import json
import unittest
from unittest.mock import patch

from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.split_turso import split_database_name
from theseus_repo_search.turso_group_reader import TursoGroupReader
from theseus_repo_search.http_json import request_json

ITEM = AcceptedCorpus("fixture", "tag", "asset", "receipt", "descriptor",
                      "a"*64, "b"*64, split_projection_sha256="c"*64)
CATALOG = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1", "owner/repo", (ITEM,))
SUFFIX = "-fixture.aws-eu-central-1.turso.io"
HOST = split_database_name(ITEM) + SUFFIX


class ReaderTests(unittest.TestCase):
    def reader(self):
        return TursoGroupReader(CATALOG, hostname_suffix=SUFFIX, token="synthetic-reader")

    def test_exact_host_and_bound_arguments(self):
        payload = {"results":[{"type":"ok","response":{"type":"execute","result":{
            "cols":[{}],"rows":[[{"type":"text","value":"ok"}]]}}},
            {"type":"ok","response":{"type":"close"}}]}
        with patch("theseus_repo_search.turso_group_reader.request_json", return_value=payload) as send:
            row = self.reader()(ITEM).execute("SELECT ?", ("fixture",)).fetchone()
        self.assertEqual(row, ("ok",))
        req = send.call_args.args[0]
        self.assertEqual(req.full_url, "https://"+HOST+"/v2/pipeline")
        self.assertEqual(json.loads(req.data)["requests"][0]["stmt"]["args"], [{"type":"text","value":"fixture"}])
        self.assertFalse(send.call_args.kwargs["follow_redirects"])
        self.assertEqual(send.call_args.kwargs["max_bytes"], 4*1024*1024)

    def test_unknown_host_and_item_rejected_before_io(self):
        reader = self.reader()
        with patch("theseus_repo_search.turso_group_reader.request_json") as send:
            with self.assertRaises(RepoSearchError):
                reader.query_rows("unexpected.invalid","synthetic-reader","SELECT 1")
            with self.assertRaises(RepoSearchError):
                reader(AcceptedCorpus("other","tag","asset","receipt","descriptor","a"*64,"b"*64,
                                      split_projection_sha256="c"*64))
            send.assert_not_called()

    def test_invalid_configuration(self):
        for suffix, token in [(SUFFIX,""), ("-fixture.turso.io.evil.invalid","synthetic"), ("https://bad","synthetic")]:
            with self.assertRaises(RepoSearchError):
                TursoGroupReader(CATALOG, hostname_suffix=suffix, token=token)

    def test_auth_rejection_distinct_from_transport_failure(self):
        import urllib.error
        for status, expected in [(401, "UNAVAILABLE_TURSO_AUTH"),
                                 (403, "UNAVAILABLE_TURSO_AUTH"),
                                 (429, "TURSO_HTTP_ERROR"),
                                 (503, "TURSO_HTTP_ERROR")]:
            with self.subTest(status=status), patch("urllib.request.build_opener") as build:
                build.return_value.open.side_effect = urllib.error.HTTPError(
                    "https://" + HOST, status, "fixture", {}, io.BytesIO(b"private response"))
                with self.assertRaises(RepoSearchError) as caught:
                    self.reader()(ITEM).execute("SELECT 1")
                self.assertEqual(caught.exception.code, expected)
                self.assertNotIn("private response", str(caught.exception))
                build.return_value.open.assert_called_once()

    def test_bounded_json_refuses_oversize(self):
        import urllib.request
        with patch("urllib.request.build_opener") as build:
            build.return_value.open.return_value = io.BytesIO(b'{"x":"long"}')
            with self.assertRaisesRegex(RepoSearchError,"response too large"):
                request_json(urllib.request.Request("https://fixture.invalid"),timeout=1,
                             transport_code="TRANSPORT",invalid_code="INVALID",service="fixture",
                             follow_redirects=False,max_bytes=5)
            build.assert_called_once()

    def test_redirect_handler_returns_no_request(self):
        import urllib.request
        with patch("urllib.request.build_opener") as build:
            build.return_value.open.return_value=io.BytesIO(b'{}')
            request_json(urllib.request.Request("https://fixture.invalid"),timeout=1,
                         transport_code="TRANSPORT",invalid_code="INVALID",service="fixture",
                         follow_redirects=False,max_bytes=5)
            handler = build.call_args.args[0]
            self.assertIsNone(handler.redirect_request(None,None,302,"redirect",{},"https://other.invalid"))
