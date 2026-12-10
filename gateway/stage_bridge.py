"""Validate the local CLI stage protocol before generating correlated spans."""
import json

PREFIX = b"REPO_SEARCH_STAGE_V1 "
STAGES = frozenset({"turso.connect", "turso.query", "kusto.connect", "kusto.query",
                    "duckdb.query", "graph.cache", "postgres.resolve", "postgres.connect",
                    "postgres.inventory", "postgres.identity", "postgres.query"})
MAX_EVENTS = 512
FIELDS = {"stage", "start_unix_ns", "duration_ns", "outcome"}


def valid_event(row, lower, upper):
    if not isinstance(row, dict) or set(row) != FIELDS:
        return False
    start, duration = row["start_unix_ns"], row["duration_ns"]
    return (isinstance(row["stage"], str) and row["stage"] in STAGES
            and row["outcome"] in ("OK", "ERROR")
            and type(start) is int and type(duration) is int
            and lower <= start <= upper and 0 <= duration <= 120_000_000_000
            and start + duration <= upper)


def collect_events(stderr, lower, upper, *, interrupted=False):
    """Return sanitized observations, observed coverage, and non-stage stderr."""
    if len(stderr) > 1_000_000:
        return [], "PARTIAL", b""
    events: list[dict[str, object]] = []
    diagnostic = []
    partial = interrupted
    for line in stderr.splitlines():
        if not line.startswith(PREFIX):
            diagnostic.append(line)
            continue
        try:
            row = json.loads(line[len(PREFIX):])
        except (ValueError, RecursionError):
            partial = True
            continue
        if len(events) < MAX_EVENTS and valid_event(row, lower, upper):
            events.append(row)
        else:
            partial = True
    status = "PARTIAL" if partial else ("OBSERVED" if events else "NOT_OBSERVED")
    return events, status, b"\n".join(diagnostic)


def stage_summary(events):
    summary: dict[str, dict[str, int]] = {}
    for event in events:
        row = summary.setdefault(event["stage"], {"calls": 0, "errors": 0, "duration_ns": 0})
        row["calls"] += 1
        row["errors"] += int(event["outcome"] == "ERROR")
        row["duration_ns"] += event["duration_ns"]
    return summary
