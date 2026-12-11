"""Read-only logical capacity observations for the Git-owned Neon shard roster."""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from shard_plan import SHARDS, shard_config

API_ROOT = "https://console.neon.tech/api/v2"
MAX_RESPONSE = 65536
# Planning policy for the current Free projects; not a provider quota mutation.
NETWORK_LIMIT_BYTES = 5_000_000_000
NETWORK_RESERVE_BYTES = 1_000_000_000
NETWORK_SAMPLE_MAX_AGE_SECONDS = 600


def _timestamp(value):
    if not isinstance(value, str):
        raise TypeError("missing timestamp")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("missing timestamp timezone")
    try:
        return parsed.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("timestamp outside UTC range") from exc


def network_row(shard, project, now):
    base = {"metric": "data_transfer_bytes", "policy_limit_bytes": NETWORK_LIMIT_BYTES,
            "observed_at": now.isoformat(), "provider_meter_age": "UNKNOWN"}
    if not isinstance(project, dict) or project.get("id") != shard_config(shard)["project_id"]:
        return {**base, "status": "UNKNOWN"}
    used = project.get("data_transfer_bytes")
    try:
        start = _timestamp(project.get("consumption_period_start"))
        end = _timestamp(project.get("consumption_period_end"))
        if type(used) is not int or used < 0 or not start <= now < end:
            raise ValueError("invalid transfer observation")
    except (ValueError, TypeError):
        return {**base, "status": "UNKNOWN"}
    limit = NETWORK_LIMIT_BYTES
    status = ("FULL" if used >= limit else "CRITICAL" if used * 10 >= limit * 9
              else "WARNING" if used * 5 >= limit * 4 else "OK")
    return {**base, "status": status, "used_bytes": used,
            "remaining_bytes": max(0, limit-used), "used_basis_points": used*10000//limit,
            "period_start": start.isoformat(), "period_end": end.isoformat()}


def network_plan(row, reservation_bytes, now):
    """Conservative planning only. Never grants production admission."""
    unknown = {"status": "UNKNOWN", "admission": "NOT_AUTHORIZED"}
    try:
        observed = _timestamp(row.get("observed_at"))
        start, end = _timestamp(row.get("period_start")), _timestamp(row.get("period_end"))
        used = row.get("used_bytes")
        if (row.get("status") not in ("OK", "WARNING", "CRITICAL", "FULL")
                or row.get("metric") != "data_transfer_bytes"
                or row.get("policy_limit_bytes") != NETWORK_LIMIT_BYTES
                or type(used) is not int or used < 0
                or type(reservation_bytes) is not int or reservation_bytes < 0
                or not start <= observed <= now < end
                or (now-observed).total_seconds() > NETWORK_SAMPLE_MAX_AGE_SECONDS):
            return unknown
    except (ValueError, TypeError, AttributeError):
        return unknown
    ceiling = NETWORK_LIMIT_BYTES - NETWORK_RESERVE_BYTES
    return {"status": "PLANNING_OK" if used + reservation_bytes <= ceiling else "BLOCKED",
            "admission": "NOT_AUTHORIZED", "planned_bytes": used + reservation_bytes,
            "ceiling_bytes": ceiling, "provider_meter_age": "UNKNOWN"}


def transfer_veto(read, shards, *, now=None):
    """Negative-only guard: reserve search capacity, never grant admission."""
    selected = tuple(shards)
    if not selected or len(set(selected)) != len(selected) or set(selected) - set(SHARDS):
        raise ValueError("invalid transfer roster")
    now = datetime.now(UTC) if now is None else now
    rows = []
    for shard in selected:
        try:
            project = read(shard, "project")
        except (OSError, ValueError, TypeError, KeyError):
            project = None
        network = network_row(shard, project, now)
        status = network["status"]
        veto = ("UNKNOWN" if status == "UNKNOWN" else
                "NO_VETO" if status == "OK" else "BLOCKED")
        rows.append({"shard_id": shard, "status": veto, "network": network})
    statuses = {row["status"] for row in rows}
    status = "BLOCKED" if "BLOCKED" in statuses else "UNKNOWN" if "UNKNOWN" in statuses else "NO_VETO"
    return {"schema": "theseus.repo-search-transfer-veto.v1", "status": status,
            "admission": "NOT_AUTHORIZED", "shards": rows}


def transfer_check_outcome(path, roster, outcome, revision, run_id):
    """Runner-level outcome, never an admission or an invented provider verdict."""
    result = {"schema": "theseus.repo-search-transfer-check-outcome.v1",
              "status": "CHECK_INCOMPLETE", "provider_status": None,
              "check_outcome": outcome, "admission": "NOT_AUTHORIZED",
              "git_revision": revision, "run_id": run_id, "shards": list(roster)}
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_RESPONSE+1)
        if len(raw) > MAX_RESPONSE:
            return result
        observed = json.loads(raw)
        if (not isinstance(observed, dict)
                or observed.get("schema") != "theseus.repo-search-transfer-veto.v1"
                or observed.get("admission") != "NOT_AUTHORIZED"
                or observed.get("git_revision") != revision or observed.get("run_id") != run_id):
            return result
        rows = observed["shards"]
        if tuple(row["shard_id"] for row in rows) != tuple(roster):
            return result
        statuses = {row["status"] for row in rows}
        if not statuses or not statuses <= {"NO_VETO", "UNKNOWN", "BLOCKED"}:
            return result
        status = "BLOCKED" if "BLOCKED" in statuses else "UNKNOWN" if "UNKNOWN" in statuses else "NO_VETO"
        if observed.get("status") != status or outcome != ("success" if status == "NO_VETO" else "failure"):
            return result
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return result
    return {**result, "status": "OBSERVED", "provider_status": status}


def _transfer_roster(selected, include_gateway):
    if selected not in SHARDS or include_gateway not in ("0", "1"):
        raise ValueError("invalid transfer roster")
    return ("01", selected) if include_gateway == "1" and selected != "01" else (selected,)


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


def capacity_snapshot(read, *, shards=None, now=None):
    now = datetime.now(UTC) if now is None else now
    selected = tuple(sorted(SHARDS)) if shards is None else tuple(shards)
    if not selected or len(set(selected)) != len(selected) or set(selected) - set(SHARDS):
        raise ValueError("invalid capacity roster")

    def observe(shard):
        try:
            project = read(shard, "project")
        except (OSError, ValueError, TypeError, KeyError):
            project = None
        try:
            branch = read(shard, "branch") if project is not None else None
        except (OSError, ValueError, TypeError, KeyError):
            branch = None
        return {**capacity_row(shard, project, branch), "network": network_row(shard, project, now)}

    with ThreadPoolExecutor(max_workers=min(4, len(selected))) as executor:
        rows = list(executor.map(observe, selected))
    observed = sum(row["status"] != "UNKNOWN" for row in rows)
    network_observed = sum(row["network"]["status"] != "UNKNOWN" for row in rows)
    return {"schema": "theseus.repo-search-neon-capacity.v1",
            "observed_at": now.isoformat(),
            "network_status": "OBSERVED" if network_observed == len(rows) else "DEGRADED",
            "network_observed_shards": network_observed,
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
    args = sys.argv[1:]
    if args == ["--finalize-transfer-veto"]:
        roster = _transfer_roster(selected, os.environ.get("RS_TRANSFER_INCLUDE_GATEWAY", "0"))
        result = transfer_check_outcome(Path(os.environ["RS_TRANSFER_RECEIPT"]), roster,
                                        os.environ["VETO_OUTCOME"], os.environ["GITHUB_SHA"],
                                        os.environ["GITHUB_RUN_ID"])
        print(json.dumps(result, sort_keys=True))
        return
    try:
        read = metadata_reader(os.environ.get("NEON_API_KEY", ""))
    except ValueError:
        def read(*_):
            raise OSError("capacity credential unavailable")
    if args:
        if args != ["--transfer-veto"] or selected not in SHARDS:
            raise ValueError("invalid transfer veto invocation")
        roster = _transfer_roster(selected, os.environ.get("RS_TRANSFER_INCLUDE_GATEWAY", "0"))
        result = transfer_veto(read, roster)
    else:
        result = capacity_snapshot(read, shards=(selected,) if selected else None)
    print(json.dumps({**result, "git_revision": os.environ["GITHUB_SHA"],
                      "run_id": os.environ["GITHUB_RUN_ID"]}, sort_keys=True))


if __name__ == "__main__":
    main()
