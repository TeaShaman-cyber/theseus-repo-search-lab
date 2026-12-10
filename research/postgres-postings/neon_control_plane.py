"""Resolve one fixed-role Neon loader URI without persisting per-shard secrets."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from hosted_materialize import LoaderFailure
from runtime_postgres import connection_options
from shard_plan import shard_config

API_ROOT = "https://console.neon.tech/api/v2"
MAX_RESPONSE = 8192
RETRYABLE_HTTP = frozenset((423, 429, 500, 502, 503, 504))


ALLOWED_ROLES = frozenset(("repo_search_loader", "repo_search_reader", "repo_search_owner"))


def _request(shard_id: str, api_key: str, role: str):
    if role not in ALLOWED_ROLES:
        raise LoaderFailure("CONTROL_PLANE_ROLE", "unsupported Neon role")
    config = shard_config(shard_id)
    query = urllib.parse.urlencode({
        "branch_id": config["branch_id"],
        "database_name": "repo_search",
        "role_name": role,
        "pooled": "false",
    })
    url = f"{API_ROOT}/projects/{config['project_id']}/connection_uri?{query}"
    return urllib.request.Request(
        url,
        headers={"Accept": "application/json", "Authorization": f"Bearer {api_key}"},
        method="GET",
    )


def resolve_role_uri(shard_id: str, api_key: str, role: str, *, opener=urllib.request.urlopen,
                     pause=time.sleep) -> str:
    if not api_key or len(api_key) > 512:
        raise LoaderFailure("CONTROL_PLANE_AUTH", "missing Neon control-plane credential")
    request = _request(shard_id, api_key, role)
    for attempt in range(1, 4):
        try:
            with opener(request, timeout=15) as response:
                raw = response.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise LoaderFailure("CONTROL_PLANE_RESPONSE", "oversized Neon response")
                payload = json.loads(raw)
        except urllib.error.HTTPError as exc:
            if exc.code in RETRYABLE_HTTP and attempt < 3:
                pause(attempt)
                continue
            code = "CONTROL_PLANE_AUTH" if exc.code in (401, 403) else "CONTROL_PLANE_HTTP"
            raise LoaderFailure(code, "Neon control-plane request failed") from None
        except (urllib.error.URLError, TimeoutError):
            if attempt < 3:
                pause(attempt)
                continue
            raise LoaderFailure("CONTROL_PLANE_NETWORK", "Neon control-plane unavailable") from None
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError):
            raise LoaderFailure("CONTROL_PLANE_RESPONSE", "invalid Neon response") from None
        if not isinstance(payload, dict) or set(payload) != {"uri"} or not isinstance(payload["uri"], str):
            raise LoaderFailure("CONTROL_PLANE_RESPONSE", "invalid Neon response")
        options = connection_options(payload["uri"])
        config = shard_config(shard_id)
        if (options["host"] != config["host"] or options["dbname"] != "repo_search"
                or options["user"] != role):
            raise LoaderFailure("CONTROL_PLANE_RESPONSE", "unexpected Neon connection identity")
        return payload["uri"]
    raise AssertionError("unreachable control-plane retry state")



def resolve_loader_uri(shard_id: str, api_key: str, *, opener=urllib.request.urlopen,
                       pause=time.sleep) -> str:
    return resolve_role_uri(shard_id, api_key, "repo_search_loader", opener=opener, pause=pause)


def write_loader_uri(path: Path, uri: str) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, 0o600)
    try:
        os.write(fd, uri.encode("utf-8"))
        os.fchmod(fd, 0o600)
    finally:
        os.close(fd)


def main() -> None:
    shard_id = os.environ["RS_SHARD_ID"]
    path = Path(os.environ["REPO_SEARCH_POSTGRES_LOAD_DSN_FILE"])
    role = os.environ.get("NEON_ROLE", "repo_search_loader")
    uri = resolve_role_uri(shard_id, os.environ.get("NEON_API_KEY", ""), role)
    write_loader_uri(path, uri)
    config = shard_config(shard_id)
    print(json.dumps({
        "status": "RESOLVED",
        "shard_id": shard_id,
        "project_id": config["project_id"],
        "branch_id": config["branch_id"],
        "role": role,
        "database": "repo_search",
    }, sort_keys=True))


if __name__ == "__main__":
    main()
