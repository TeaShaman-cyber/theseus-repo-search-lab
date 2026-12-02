"""Opt-in Preview reader from a dedicated Azure Key Vault secret.

Source-only candidate. No provisioning, minting, cross-request cache or
automatic fallback. The provider enforces actual SQL permissions.
"""
import re
import threading
import time
import urllib.request

from runtime_kusto import capture_workload_identity, request_workload_token
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.http_json import request_json
from theseus_repo_search.turso_group_reader import TursoGroupReader

CODE = "UNAVAILABLE_TURSO_AUTH"
SECRET = "repo-search-turso-read-token"
HOST_SUFFIX = "-saymondzen.aws-eu-central-1.turso.io"


def _reader(catalog, env, headers):
    name = env.get("REPO_SEARCH_TURSO_KEY_VAULT_NAME", "")
    if "--" in name or not re.fullmatch(r"[a-z][a-z0-9-]{1,22}[a-z0-9]", name):
        raise RepoSearchError(CODE, "invalid dedicated vault configuration")
    token = request_workload_token(env, headers, resource="https://vault.azure.net",
                                   code=CODE, send=request_json)
    secret_url = f"https://{name}.vault.azure.net/secrets/{SECRET}"
    req = urllib.request.Request(secret_url + "?api-version=2025-07-01",
        headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    result = request_json(req, timeout=5, transport_code=CODE, invalid_code=CODE,
                          service="Turso reader secret", follow_redirects=False, max_bytes=65536)
    if not isinstance(result, dict):
        raise RepoSearchError(CODE, "invalid reader secret")
    value, attrs, identity = result.get("value"), result.get("attributes"), result.get("id")
    if (not isinstance(identity, str)
            or not re.fullmatch(re.escape(secret_url) + r"/[a-fA-F0-9]{32}", identity)
            or not isinstance(attrs, dict) or attrs.get("enabled") is not True
            or type(attrs.get("exp")) is not int or attrs["exp"] <= time.time()
            or (attrs.get("nbf") is not None and
                (type(attrs["nbf"]) is not int or attrs["nbf"] > time.time()))
            or not isinstance(value, str) or not 0 < len(value) <= 16384
            or any(c.isspace() for c in value)):
        raise RepoSearchError(CODE, "reader secret not qualified")
    return TursoGroupReader(catalog, hostname_suffix=HOST_SUFFIX, token=value)


def request_vault_reader(catalog, env, headers):
    """One lazy attempt per request, including failure, across fan-out threads."""
    identity, assertion = capture_workload_identity(env, headers)
    identity["REPO_SEARCH_TURSO_KEY_VAULT_NAME"] = env.get("REPO_SEARCH_TURSO_KEY_VAULT_NAME", "")
    lock = threading.Lock()
    attempted = False
    reader = None

    def connect(item):
        nonlocal attempted, reader
        with lock:
            if not attempted:
                attempted = True
                reader = _reader(catalog, identity, assertion)
            if reader is None:
                raise RepoSearchError(CODE, "reader secret unavailable")
        return reader(item)

    return connect
