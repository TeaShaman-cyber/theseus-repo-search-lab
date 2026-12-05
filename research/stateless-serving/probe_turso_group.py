"""One bounded operator-only read of the accepted Turso group.

No persistent credential, no SQL mutation, no cloud deployment.
Run on the governed workbench with its existing Turso management proxy.
"""
import json
import time
import urllib.request
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.http_json import request_json
from theseus_repo_search.turso_group_reader import TursoGroupReader
from theseus_repo_search.turso_materializer import TursoHttpClient
from theseus_repo_search.turso_query import search_reader_catalog, search_turso_catalog

PROXY = "https://turso.int.exe.xyz"
ORG = "saymondzen"
GROUP = "repo-search"
SOURCE = "theseus-digamma"
QUERY = "lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero"


def group_reader(catalog):
    url = f"{PROXY}/v1/organizations/{ORG}/groups/{GROUP}/auth/tokens?expiration=5m&authorization=read-only"
    response = request_json(urllib.request.Request(url,method="POST"),
                            timeout=15, transport_code="GROUP_AUTH_UNAVAILABLE",
                            invalid_code="GROUP_AUTH_INVALID", service="Turso group authorization",
                            follow_redirects=False,max_bytes=8192)
    if not isinstance(response,dict) or not isinstance(response.get("jwt"),str):
        raise ValueError("GROUP_AUTH_INVALID")  # noqa: TRY004 - malformed remote response, not caller type
    reader = TursoGroupReader(catalog,hostname_suffix="-saymondzen.aws-eu-central-1.turso.io",
                              token=response["jwt"])
    return reader


def main():
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    reader = group_reader(catalog)
    started=time.monotonic()
    result=search_reader_catalog(catalog,reader,query=QUERY,limit=5,mode="evidence",workers=8)
    elapsed=round((time.monotonic()-started)*1000)
    print(json.dumps({"phase":"federation","searched":result.searched_corpora,
                      "unavailable":[{"source":r.source_id,"code":r.code} for r in result.unavailable_corpora],
                      "hits":len(result.hits),"sources":sorted({h.source_id for h in result.hits}),
                      "elapsed_ms":elapsed,"catalog_sha256":result.catalog_sha256}),flush=True)
    reference=search_turso_catalog(catalog,TursoHttpClient(organization=ORG,platform_base_url=PROXY),
                                  query=QUERY,limit=5,mode="evidence",source_id=SOURCE)
    direct=search_reader_catalog(catalog,reader,query=QUERY,limit=5,mode="evidence",source_id=SOURCE)
    assert direct.searched_corpora==reference.searched_corpora==1
    assert direct==reference
    assert direct.hits
    fingerprint=sha256(json.dumps(asdict(direct),sort_keys=True).encode()).hexdigest()
    print(json.dumps({"phase":"single_source_parity","status":"PASS","sha256":fingerprint}),flush=True)
    if result.searched_corpora!=len(catalog.corpora) or result.unavailable_corpora:
        raise SystemExit("PARTIAL_FEDERATION")
    assert [h for h in result.hits if h.source_id==SOURCE]
    print("ALL_CATALOG_READS_PASS",flush=True)


if __name__=="__main__":
    main()
