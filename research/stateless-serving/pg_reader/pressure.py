"""Optional operator-owned negative admission policy for remote FDW shards."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from theseus_repo_search.errors import RepoSearchError

_REMOTE = frozenset(f"{i:02d}" for i in range(2, 11))


@dataclass(frozen=True)
class ReadPressure:
    blocked: frozenset[str]
    scoped_only: frozenset[str]

    def reason(self, shard: str, *, scoped: bool) -> str | None:
        if not (self.blocked or self.scoped_only):
            return None
        if not isinstance(shard, str) or shard not in {"shard-01", *("shard-" + s for s in _REMOTE)}:
            return "SHARD_PRESSURE_UNKNOWN"
        if shard in self.blocked:
            return "SHARD_PRESSURE_VETO"
        if not scoped and shard in self.scoped_only:
            return "SHARD_PRESSURE_SCOPED_ONLY"
        return None


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate pressure field")
        result[key] = value
    return result


def parse_pressure(raw, *, now=None):
    """No provider assertion: expiry ends the operator restriction, not an outage."""
    if raw is None:
        return None
    now = datetime.now(UTC) if now is None else now
    try:
        if not isinstance(raw, str) or not 1 <= len(raw) <= 1024:
            raise ValueError("invalid pressure configuration size")
        value = json.loads(raw, object_pairs_hook=_unique_pairs)
        if not isinstance(value, dict) or set(value) != {"until", "blocked", "scoped_only"}:
            raise ValueError("invalid pressure fields")
        until = value["until"]
        if not isinstance(until, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T00:00:00Z", until):
            raise ValueError("invalid pressure expiry")
        end = datetime.fromisoformat(until)
        if end.day != 1 or end > now + timedelta(days=31):
            raise ValueError("expiry must be a monthly boundary within 31 days")
        groups = []
        for field in ("blocked", "scoped_only"):
            rows = value[field]
            if (not isinstance(rows, list) or not all(isinstance(s, str) and s in _REMOTE for s in rows)
                    or len(set(rows)) != len(rows)):
                raise ValueError("invalid remote shard roster")
            groups.append(frozenset("shard-" + s for s in rows))
        blocked, scoped_only = groups
        if blocked & scoped_only:
            raise ValueError("overlapping pressure rosters")
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "invalid PostgreSQL read pressure policy") from None
    return ReadPressure(blocked, scoped_only) if now < end else None
