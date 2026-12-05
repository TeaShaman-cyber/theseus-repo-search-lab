"""Operator-only expiry and renewal witness; no deployment or stored credential."""
import base64
import json
import time
import urllib.request
from pathlib import Path

from probe_turso_group import GROUP, ORG, PROXY, QUERY, SOURCE, group_reader

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.http_json import request_json
from theseus_repo_search.turso_group_reader import TursoGroupReader
from theseus_repo_search.turso_query import search_reader_catalog


def main():
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    url = f"{PROXY}/v1/organizations/{ORG}/groups/{GROUP}/auth/tokens?expiration=10s&authorization=read-only"
    payload = request_json(urllib.request.Request(url, method="POST"),
                           timeout=15, transport_code="GROUP_AUTH_UNAVAILABLE",
                           invalid_code="GROUP_AUTH_INVALID", service="Turso group authorization",
                           follow_redirects=False, max_bytes=8192)
    try:
        if not isinstance(payload, dict):
            raise TypeError("invalid authorization response")
        token = payload["jwt"]
        part = token.split(".")[1]
        expiry = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["exp"]
    except (TypeError, ValueError, KeyError, IndexError, AttributeError):
        raise SystemExit("EXPIRY_UNQUALIFIED") from None
    # Unverified expiry claim is used only to schedule the bounded test.
    # Actual authorization is determined by the live data-plane response.
    if type(expiry) is not int or not 0 < expiry - time.time() <= 25:
        raise SystemExit("EXPIRY_UNQUALIFIED")
    reader = TursoGroupReader(catalog, hostname_suffix="-saymondzen.aws-eu-central-1.turso.io", token=token)

    def search(active_reader):
        result = search_reader_catalog(catalog, active_reader, query=QUERY,
                                       limit=5, mode="evidence", source_id=SOURCE)
        print(json.dumps({"searched": result.searched_corpora,
                          "hits": len(result.hits),
                          "unavailable": [r.code for r in result.unavailable_corpora]}), flush=True)
        return result

    before = search(reader)
    if before.searched_corpora != 1 or not before.hits or before.unavailable_corpora:
        raise SystemExit("BEFORE_EXPIRY_FAILED")
    wait = max(0, expiry - time.time() + 2)
    if wait > 25:
        raise SystemExit("EXPIRY_UNQUALIFIED")
    time.sleep(wait)
    after = search(reader)
    if after.searched_corpora != 0 or after.hits or [r.code for r in after.unavailable_corpora] != ["UNAVAILABLE_TURSO_AUTH"]:
        raise SystemExit("EXPIRY_CONTRACT_FAILED")
    renewed = search(group_reader(catalog))
    if renewed != before:
        raise SystemExit("RENEWAL_PARITY_FAILED")
    print("LIVE_EXPIRY_AND_RENEWAL_PASS", flush=True)


if __name__ == "__main__":
    main()
