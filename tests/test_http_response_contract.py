"""Offline transport and protocol fault injection (#252)."""
import http.client
import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.kusto_query import KustoClient
from theseus_repo_search.turso_materializer import TursoHttpClient


def kusto_frames():
    return [
        {"FrameType": "DataSetHeader", "Version": "v2.0", "IsProgressive": False},
        {"FrameType": "DataTable", "TableKind": "PrimaryResult", "Columns": [{"ColumnName": "n", "ColumnType": "long"}], "Rows": [[1]]},
        {"FrameType": "DataSetCompletion", "HasErrors": False, "Cancelled": False},
    ]


def execute(rows):
    return {"type": "ok", "response": {"type": "execute", "result": {"rows": rows, "cols": [{"name": "n"}]}}}


def closed():
    return {"type": "ok", "response": {"type": "close"}}


class HttpContractTests(unittest.TestCase):
    def setUp(self):
        with patch("subprocess.check_output", return_value="fixture-token"):
            self.kusto = KustoClient("https://cluster.region.kusto.windows.net", "db")
        self.turso = TursoHttpClient(organization="fixture")

    def test_both_clients_reject_ambiguous_json_and_protocol_errors(self):
        calls = [lambda: self.kusto.query("print n=1"),
                 lambda: self.turso._json_request("GET", "https://example.invalid")]
        for call in calls:
            for body in (b'{"x":1,"x":2}', b'{"x":NaN}', b'\xff', b'{'):
                with self.subTest(body=body), patch("urllib.request.urlopen", return_value=io.BytesIO(body)), self.assertRaises(RepoSearchError):
                    call()
            for exc in (http.client.IncompleteRead(b"partial"), http.client.BadStatusLine("secret-marker"), ConnectionResetError("secret-marker")):
                with self.subTest(error=type(exc)), patch("urllib.request.urlopen", side_effect=exc), self.assertRaises(RepoSearchError) as caught:
                    call()
                self.assertNotIn("secret-marker", str(caught.exception))

    def test_error_body_is_not_disclosed_and_no_retry(self):
        error = urllib.error.HTTPError("https://example.invalid", 429, "busy", {}, io.BytesIO(b"secret-marker"))
        with patch("urllib.request.urlopen", side_effect=error) as send, self.assertRaises(RepoSearchError) as caught:
            self.turso._json_request("POST", "https://example.invalid?token=secret-marker")
        self.assertNotIn("secret-marker", str(caught.exception))
        self.assertIn("429", str(caught.exception))
        send.assert_called_once()

    def test_kusto_requires_explicit_terminal_success_and_rectangular_rows(self):
        for variant in ("missing_flag", "cancelled", "non_row", "wrong_width", "early_completion", "progressive"):
            frames = kusto_frames()
            if variant == "missing_flag":
                frames[-1].pop("HasErrors")
            elif variant == "cancelled":
                frames[-1]["Cancelled"] = True
            elif variant == "non_row":
                frames[1]["Rows"] = [1]
            elif variant == "wrong_width":
                frames[1]["Rows"] = [[1, 2]]
            elif variant == "early_completion":
                frames[1], frames[2] = frames[2], frames[1]
            else:
                frames[0]["IsProgressive"] = True
            with self.subTest(variant=variant), patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(frames).encode())), self.assertRaises(RepoSearchError):
                self.kusto.query("print n=1")

    def test_valid_kusto(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(kusto_frames()).encode())):
            self.assertEqual(self.kusto.query("print n=1"), [[1]])

    def test_hrana_both_paths_reject_same_malformed_responses(self):
        good = execute([[{"type": "integer", "value": "1"}]])
        variants = [
            [good], [good, closed(), closed()], [good, {"type": "error"}],
            [execute([1]), closed()],
            [execute([[{"type": "integer", "value": "not-int"}]]), closed()],
            [execute([[{"type": "float", "value": "NaN"}]]), closed()],
            [execute([[{"type": "integer", "value": str(2**63)}]]), closed()],
            [execute([[{"type": "text", "value": "a"}, {"type": "text", "value": "b"}]]), closed()],
        ]
        for results in variants:
            for call in (lambda: self.turso._pipeline("db.example", "token", ["SELECT 1"]),
                         lambda: self.turso.query_rows("db.example", "token", "SELECT 1")):
                with self.subTest(results=results), patch.object(self.turso, "_json_request", return_value={"results": results}), self.assertRaises(RepoSearchError):
                    call()

    def test_valid_hrana(self):
        with patch.object(self.turso, "_json_request", return_value={"results": [execute([[{"type": "integer", "value": "1"}]]), closed()]}):
            self.assertEqual(self.turso.query_rows("db.example", "token", "SELECT 1"), [(1,)])
            self.assertEqual(self.turso._pipeline("db.example", "token", ["SELECT 1"]), [[(1,)]])

    def test_only_explicit_http_404_means_database_absent(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b"null")), self.assertRaises(RepoSearchError):
            self.turso.get_database("fixture")
        error = urllib.error.HTTPError("https://example.invalid", 404, "not found", {}, io.BytesIO(b""))
        with patch("urllib.request.urlopen", side_effect=error):
            self.assertIsNone(self.turso.get_database("fixture"))

    def test_empty_body_only_allowed_by_turso_transport_contract(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b"")):
            self.assertEqual(self.turso._json_request("PATCH", "https://example.invalid"), {})
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b"")), self.assertRaises(RepoSearchError):
            self.kusto.query("print n=1")

    def test_failed_upload_closes_connection_without_retry_or_secret(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "fixture.sqlite"
            path.write_bytes(b"fixture")
            connection = Mock()
            connection.send.side_effect = ConnectionResetError("secret-marker")
            with patch("http.client.HTTPSConnection", return_value=connection) as connect, self.assertRaises(RepoSearchError) as caught:
                self.turso.upload_sqlite("db.example", "token", path)
            self.assertEqual(caught.exception.code, "TURSO_UPLOAD_FAILED")
            self.assertNotIn("secret-marker", str(caught.exception))
            connect.assert_called_once()
            connection.send.assert_called_once()
            connection.close.assert_called_once()
