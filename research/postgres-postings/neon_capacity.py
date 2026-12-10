"""Read-only logical capacity observations for the Git-owned Neon shard roster."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from shard_plan import SHARDS, shard_config

API_ROOT = "https://console.neon.tech/api/v2"
MAX_RESPONSE = 65536


def capacity_row(shard, project, branch):
    cfg = shard_config(shard)
    base = {"shard_id": shard, "project_id": cfg["project_id"], "branch_id": cfg["branch_id"]}
    if not isinstance(project, dict) or not isinstance(branch, dict):
        return {**base, "status": "UNKNOWN"}
    limit = project.get("branch_logical_size_limit_bytes")
    size = branch.get("logical_size")
    if (project.get("id") != cfg["project_id"] or branch.get("id") != cfg["branch_id"]
            or branch.get("project_id") != cfg["project_id"]
            or type(size) is not int or size < 0 or type(limit) is not int or limit <= 0):
        return {**base, "status": "UNKNOWN"}
    state = branch.get("current_state")
    status = ("FULL" if size >= limit else "CRITICAL" if size * 10 >= limit * 9
              else "WARNING" if size * 5 >= limit * 4 else "OK")
    return {**base, "status": status, "logical_bytes": size, "limit_bytes": limit,
            "free_bytes": max(0, limit-size), "used_basis_points": size*10000//limit,
            "branch_state": state if state in ("ready", "init", "archived") else "UNKNOWN"}


def capacity_snapshot(read, *, shards=None):
    selected = tuple(sorted(SHARDS)) if shards is None else tuple(shards)
    if not selected or len(set(selected)) != len(selected) or set(selected) - set(SHARDS):
        raise ValueError("invalid capacity roster")

    def observe(shard):
        cfg = shard_config(shard)
        try:
            return capacity_row(shard, read(shard, "project"), read(shard, "branch"))
        except (OSError, ValueError, TypeError, KeyError):
            return {"shard_id": shard, "project_id": cfg["project_id"],
                    "branch_id": cfg["branch_id"], "status": "UNKNOWN"}

    with ThreadPoolExecutor(max_workers=min(4, len(selected))) as executor:
        rows = list(executor.map(observe, selected))
    observed = sum(row["status"] != "UNKNOWN" for row in rows)
    return {"schema": "theseus.repo-search-neon-capacity.v1",
            "observed_at": datetime.now(UTC).isoformat(),
            "status": "OBSERVED" if observed == len(rows) else "DEGRADED",
            "selected_shards": len(rows), "observed_shards": observed, "shards": rows}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def metadata_reader(key, *, opener=None, pause=time.sleep):
    if not key or len(key) > 512:
        raise ValueError("missing existing Neon management credential")
    open_url = opener if opener is not None else urllib.request.build_opener(NoRedirect()).open

    def read(shard, resource):
        cfg = shard_config(shard)
        if resource not in ("project", "branch"):
            raise ValueError("unknown metadata resource")
        path = "/projects/" + cfg["project_id"]
        if resource == "branch":
            path += "/branches/" + cfg["branch_id"]
        req = urllib.request.Request(API_ROOT + path, method="GET",
                                     headers={"Accept": "application/json", "Authorization": "Bearer " + key})
        for attempt in (1, 2):
            try:
                with open_url(req, timeout=10) as response:
                    raw = response.read(MAX_RESPONSE+1)
                    if len(raw) > MAX_RESPONSE:
                        raise ValueError("oversized capacity response")
                    payload = json.loads(raw)
                if not isinstance(payload, dict) or not isinstance(payload.get(resource), dict):
                    raise TypeError("invalid capacity response")
                return payload[resource]
            except urllib.error.HTTPError as exc:
                if attempt == 1 and exc.code in (423, 429, 500, 502, 503, 504):
                    pause(1)
                    continue
                raise OSError("capacity HTTP failure") from None
            except (urllib.error.URLError, TimeoutError):
                if attempt == 1:
                    pause(1)
                    continue
                raise OSError("capacity network failure") from None
        raise AssertionError("bounded metadata read")
    return read


def main():
    if (os.environ.get("GITHUB_ACTIONS"), os.environ.get("RUNNER_ENVIRONMENT"), os.environ.get("GITHUB_REF")) != (
            "true", "github-hosted", "refs/heads/main"):
        raise ValueError("hosted main capacity observation required")
    selected = os.environ.get("RS_SHARD_ID")
    try:
        read = metadata_reader(os.environ.get("NEON_API_KEY", ""))
    except ValueError:
        def read(*_):
            raise OSError("capacity credential unavailable")
    result = capacity_snapshot(read, shards=(selected,) if selected else None)
    print(json.dumps({**result, "git_revision": os.environ["GITHUB_SHA"],
                      "run_id": os.environ["GITHUB_RUN_ID"]}, sort_keys=True))


if __name__ == "__main__":
    main()
