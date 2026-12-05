import unittest

from verify_kusto_viewer import viewer_status

COLUMNS = [{"ColumnName": name} for name in
           ("Role", "PrincipalObjectId", "PrincipalFQN")]
IDENTITY = {"clientId": "11111111-1111-1111-1111-111111111111",
            "principalId": "22222222-2222-2222-2222-222222222222",
            "tenantId": "33333333-3333-3333-3333-333333333333"}


class ViewerStatusTests(unittest.TestCase):
    def result(self, rows):
        return viewer_status({"Tables": [{"Columns": COLUMNS, "Rows": rows}]}, IDENTITY)

    def test_exact_viewer(self):
        self.assertEqual(self.result([
            ["Database repository_search Viewer", IDENTITY["principalId"], ""],
        ])["status"], "VERIFIED")

    def test_no_grant(self):
        self.assertEqual(self.result([])["status"], "NOT_GRANTED")

    def test_extra_role_not_accepted(self):
        self.assertEqual(self.result([
            ["Database repository_search Viewer", IDENTITY["principalId"], ""],
            ["Database repository_search Admin", IDENTITY["principalId"], ""],
        ])["status"], "UNEXPECTED_ROLES")

    def test_client_id_fqn(self):
        self.assertEqual(self.result([
            ["Database repository_search Viewer", "", "aadapp=" +
             IDENTITY["clientId"] + ";" + IDENTITY["tenantId"]],
        ])["status"], "VERIFIED")

    def test_malformed_inventory(self):
        self.assertEqual(viewer_status({"Tables": []}, IDENTITY)["status"], "UNKNOWN")
