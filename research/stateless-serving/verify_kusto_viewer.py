"""Read-only operator witness for the dedicated Repo Search Preview identity."""
import json
import subprocess
import urllib.request
import uuid

from runtime_kusto import CLUSTER, DATABASE

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.http_json import request_json
from theseus_repo_search.kusto_query import KustoClient

AZ = "/home/exedev/.local/bin/az-owner"
GROUP = "rg-theseus-repo-search-identity"
IDENTITY = "repo-search-preview-reader"


def viewer_status(inventory, identity):
    try:
        table = inventory["Tables"][0]
        columns = [c["ColumnName"] for c in table["Columns"]]
        indices = [columns.index(k) for k in ("Role", "PrincipalObjectId", "PrincipalFQN")]
        ids = {str(uuid.UUID(identity[k])) for k in ("clientId", "principalId")}
        tenant = str(uuid.UUID(identity["tenantId"]))
        fqns = {"aadapp=" + ident + ";" + tenant for ident in ids}
        rows = table["Rows"]
        if not isinstance(rows, list) or any(
            not isinstance(row, list) or len(row) != len(columns) for row in rows
        ):
            raise ValueError("invalid rows")
        role, obj, fqn = indices
        roles = sorted(str(row[role]) for row in rows
                       if str(row[obj]).lower() in ids or str(row[fqn]).lower() in fqns)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return {"status": "UNKNOWN"}
    status = ("VERIFIED" if roles == ["Database repository_search Viewer"]
              else "UNEXPECTED_ROLES" if roles else "NOT_GRANTED")
    return {"status": status, "roles": roles}


def main():
    identity = json.loads(subprocess.check_output(
        [AZ, "identity", "show", "-g", GROUP, "-n", IDENTITY, "-o", "json", "--only-show-errors"],
        text=True, timeout=45))
    client = KustoClient(CLUSTER, DATABASE)
    request = urllib.request.Request(
        CLUSTER + "/v1/rest/mgmt",
        data=json.dumps({"db": DATABASE, "csl": ".show database repository_search principals"}).encode(),
        headers={"Authorization": "Bearer " + client._token, "Content-Type": "application/json"},
    )
    inventory = request_json(
        request, timeout=15, transport_code="MGMT_UNAVAILABLE",
        invalid_code="MGMT_INVALID", service="ADX role inventory",
        follow_redirects=False, max_bytes=1048576,
    )
    result = viewer_status(inventory, identity)
    print(json.dumps(result), flush=True)
    return 0 if result["status"] == "VERIFIED" else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RepoSearchError, subprocess.SubprocessError, OSError, ValueError):
        print('{"status":"UNAVAILABLE"}')
        raise SystemExit(2) from None
