"""Remote exact lookup reuses the repository-owned read templates."""
import hashlib
import json
import unittest
from unittest.mock import Mock

from gce_catalog import routes_for
from gce_lookup import LookupReader, lookup_options, operation_for
from reserve_api import make_app
from starlette.testclient import TestClient
from test_gce_catalog import CATALOG, ROUTES

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256
from theseus_repo_search.errors import RepoSearchError

STATEMENT = "SELECT id FROM nodes WHERE id = ?"
SOURCE = "git-a"
TOKEN = "x"*43


class LookupTests(unittest.TestCase):
    def setUp(self):
        self.routes = routes_for(CATALOG, ROUTES)
        self.options = {"source_id": SOURCE, "catalog_sha256": accepted_catalog_sha256(CATALOG),
                        "generation_id": "1"*64, "operation": operation_for(STATEMENT),
                        "parameters": ["lean:A"]}

    def test_exact_lookup_round_trip(self):
        read = Mock(return_value={"request": self.options, "rows": [["lean:A"]]})
        reader = LookupReader(CATALOG, self.routes, SOURCE, TOKEN, read)
        self.assertEqual(reader.execute(STATEMENT, ("lean:A",)).fetchone(), ("lean:A",))
        self.assertEqual(json.loads(read.call_args.args[0].data), self.options)
        self.assertNotIn(STATEMENT, read.call_args.args[0].data.decode())

    def test_operation_and_parameters_closed(self):
        read = Mock()
        reader = LookupReader(CATALOG, self.routes, SOURCE, TOKEN, read)
        for statement, parameters in (("SELECT unknown FROM nodes", ()), (STATEMENT, ()),
                                      (STATEMENT, (True,)), (STATEMENT, ("x"*2049,))):
            with self.subTest(statement=statement, parameters=parameters), self.assertRaises(RepoSearchError):
                reader.execute(statement, parameters)
        read.assert_not_called()

    def test_invalid_identity_and_operation_rejected(self):
        for changed in ({"generation_id": "0"*64}, {"operation": "0"*64},
                        {"catalog_sha256": "0"*64}, {"parameters": [True]}, {"sql": STATEMENT}):
            with self.subTest(changed=changed), self.assertRaises(RepoSearchError):
                lookup_options(CATALOG, self.routes, {**self.options, **changed})

    def test_response_echo_and_row_shape_checked(self):
        for changed in ({"request": {**self.options, "generation_id": "0"*64}},
                        {"rows": [["lean:A", "extra"]]}, {"rows": [[True]]}):
            read = Mock(return_value={"request": self.options, "rows": [["lean:A"]], **changed})
            with self.assertRaises(RepoSearchError):
                LookupReader(CATALOG, self.routes, SOURCE, TOKEN, read).execute(STATEMENT, ("lean:A",))

    def test_http_authentication_precedes_lookup(self):
        lookup = Mock(return_value={"request": self.options, "rows": [["lean:A"]]})
        app = make_app(hashlib.sha256(TOKEN.encode()).hexdigest(), frozenset({SOURCE}), Mock(),
                       catalog=CATALOG, catalog_lookup=lookup, catalog_routes=self.routes)
        client = TestClient(app)
        self.assertEqual(client.post("/v2/lookup", json=self.options).status_code, 401)
        auth = {"Authorization": "Bearer " + TOKEN}
        self.assertEqual(client.post("/v2/lookup", json={**self.options, "operation": "0"*64}, headers=auth).status_code, 400)
        lookup.assert_not_called()
        response = client.post("/v2/lookup", json=self.options, headers=auth)
        self.assertEqual(response.status_code, 200)
        lookup.assert_called_once_with(self.options)

    def test_identity_read_cache_and_deadline(self):
        statement = "SELECT key, value FROM meta"
        options = {**self.options, "operation": operation_for(statement), "parameters": []}
        read = Mock(return_value={"request": options, "rows": [["key", "value"]]})
        reader = LookupReader(CATALOG, self.routes, SOURCE, TOKEN, read)
        self.assertEqual(reader.execute(statement).fetchall(), [("key", "value")])
        self.assertEqual(reader.execute(statement).fetchall(), [("key", "value")])
        read.assert_called_once()
        reader.deadline = 0
        with self.assertRaises(RepoSearchError):
            reader.execute(STATEMENT, ("lean:A",))
        with self.assertRaises(RepoSearchError):
            LookupReader(CATALOG, self.routes, SOURCE, "", read).execute(STATEMENT, ("lean:A",))

    def test_local_lookup_reads_bound_generation(self):
        import sys
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest.mock import patch

        from gce_lookup import MAX_ROWS, local_lookup

        cursor = Mock()
        cursor.execute.return_value = iter([("lean:A",)])
        connect = Mock(return_value=nullcontext("conn"))
        generation = Mock(return_value=nullcontext((cursor, None)))
        with patch.dict(sys.modules, {"pg_reader.reader": SimpleNamespace(open_generation=generation)}):
            read = local_lookup(CATALOG, self.routes, connect)
        self.assertEqual(read(self.options), {"request": self.options, "rows": [["lean:A"]]})
        cursor.execute.assert_called_once_with(STATEMENT, ("lean:A",))
        self.assertEqual(generation.call_args.args[2], "1"*64)
        cursor.execute.return_value = iter([("lean:A",)] * (MAX_ROWS + 1))
        with self.assertRaises(RepoSearchError):
            read(self.options)

    def test_cli_credential_applies_to_exact_lookup(self):
        cli = "y"*43
        lookup = Mock(return_value={"request": self.options, "rows": [["lean:A"]]})
        app = make_app(hashlib.sha256(TOKEN.encode()).hexdigest(), frozenset({SOURCE}), Mock(),
                       catalog=CATALOG, catalog_lookup=lookup, catalog_routes=self.routes,
                       cli_token_sha256=hashlib.sha256(cli.encode()).hexdigest())
        response = TestClient(app).post("/v2/lookup", json=self.options,
                                        headers={"Authorization": "Bearer " + cli})
        self.assertEqual(response.status_code, 200)
        lookup.assert_called_once_with(self.options)
