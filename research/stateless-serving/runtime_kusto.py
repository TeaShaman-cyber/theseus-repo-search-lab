"""Candidate Preview-only ADX reader using request-scoped workload identity.

No identity creation, secret enrollment or trust configuration is performed.
Entra validates the assertion against a separately enrolled federated identity.
The assertion is not an MCP caller authentication mechanism.
"""
import re
import urllib.parse
import urllib.request

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.http_json import request_json
from theseus_repo_search.kusto_query import KustoQueryClient

CLUSTER = "https://kvc-5fsgaeugakbztnvwjh.northeurope.kusto.windows.net"
DATABASE = "repository_search"
RESOURCE = "https://kusto.kusto.windows.net"
GUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
ASSERTION = re.compile(rb"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


def request_graph_client(env, headers):
    """Return a lazy factory; no exchange for lexical-only or zero-seed calls."""
    tenant = env.get("REPO_SEARCH_KUSTO_TENANT_ID", "")
    client_id = env.get("REPO_SEARCH_KUSTO_CLIENT_ID", "")
    preview = env.get("VERCEL_ENV") == "preview"
    values = tuple(value for key, value in headers if key.lower() == b"x-vercel-oidc-token")

    def connect():
        if not (preview and GUID.fullmatch(tenant) and GUID.fullmatch(client_id)):
            raise RepoSearchError("UNAVAILABLE_KUSTO_AUTH", "Preview reader identity not configured")
        if len(values) != 1 or len(values[0]) > 16384 or not ASSERTION.fullmatch(values[0]):
            raise RepoSearchError("UNAVAILABLE_KUSTO_AUTH", "missing or ambiguous workload assertion")
        body = urllib.parse.urlencode({
            "client_id": client_id,
            "grant_type": "client_credentials",
            "scope": RESOURCE + "/.default",
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "client_assertion": values[0].decode("ascii"),
        }).encode("ascii")
        request = urllib.request.Request(
            f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
            data=body, method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        result = request_json(
            request, timeout=8, transport_code="UNAVAILABLE_KUSTO_AUTH",
            invalid_code="UNAVAILABLE_KUSTO_AUTH", service="ADX workload exchange",
            follow_redirects=False, max_bytes=65536,
        )
        if not isinstance(result, dict) or result.get("token_type") != "Bearer":
            raise RepoSearchError("UNAVAILABLE_KUSTO_AUTH", "invalid workload exchange response")
        token = result.get("access_token")
        if not isinstance(token, str):
            raise RepoSearchError("UNAVAILABLE_KUSTO_AUTH", "missing or invalid reader authorization")
        return KustoQueryClient(CLUSTER, DATABASE, token=token)

    return connect
