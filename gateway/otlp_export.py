"""Explicit operator-only compact trace export. Default is dry run, no listener.

Explicit keyring or environment credential route; no redirect, retry, or automatic export. An
HTTP acknowledgement is not proof of visibility in Tempo.
"""
import argparse
import base64
import hashlib
import http.client
import json
import os
import re
import sqlite3
import stat
import subprocess
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote

from compact_trace import MAX_BYTES, build_request, require
from google.protobuf.message import DecodeError
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceResponse,
)

MAX_JOURNAL_BYTES = 64 * 1024 * 1024
MAX_LINE = 8 * 1024 * 1024
PATH = "/otlp/v1/traces"
KEYRING_HOST = "otlp-gateway-prod-eu-west-2.grafana.net"
KEYRING_INSTANCE = "1891821"


def endpoint_host(endpoint):
    match = re.fullmatch(r"https://(otlp-gateway-[a-z0-9-]+\.grafana\.net)/otlp/v1/traces", endpoint)
    if match is None:
        raise ValueError("GRAFANA_HTTPS_OTLP_ENDPOINT_REQUIRED")
    return match[1]


def read_request(state, ref):
    require(re.fullmatch(r"[0-9a-f]{32}", ref))
    require(state.is_absolute() and state.resolve() == state)
    directory = state.stat()
    require(stat.S_ISDIR(directory.st_mode) and directory.st_uid == os.getuid()
            and directory.st_mode & 0o077 == 0)
    path = state / "events.sqlite"
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and info.st_mode & 0o077 == 0)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        row = conn.execute("SELECT record FROM requests WHERE ref=?", (ref,)).fetchone()
    require(row is not None)
    record = json.loads(row[0])
    require(isinstance(record, dict))
    return record


def read_rows(state, ref):
    record = read_request(state, ref)
    fd = os.open(state / "spans.jsonl", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_mode & 0o077 == 0 and info.st_size <= MAX_JOURNAL_BYTES)
        rows = []
        remaining = info.st_size
        while remaining:
            line = stream.readline(min(MAX_LINE + 1, remaining))
            require(0 < len(line) <= MAX_LINE and line.endswith(b"\n"))
            remaining -= len(line)
            row = json.loads(line)
            require(isinstance(row, dict) and isinstance(row.get("attributes"), dict))
            if row["attributes"].get("repo_search.request_ref") == ref:
                rows.append(row)
                require(len(rows) <= 514)
    return rows, record


def prepare(state, ref):
    rows, record = read_rows(state, ref)
    request, receipt = build_request(rows, ref)
    require(receipt["trace_id"] == record["trace_id"])
    root = next(r for r in rows if r["name"] == "repo_search.request")
    attrs = root["attributes"]
    require(attrs.get("repo_search.journal_status") == "RECORDED")
    require(attrs.get("repo_search.status") == record["status"])
    require(attrs.get("repo_search.cli_revision") == record["cli_revision"])
    if "stage_summary" in record:
        require(json.loads(attrs["repo_search.stage_summary"]) == record["stage_summary"])
        require(receipt["observed_spans"] == 2 + sum(x["calls"] for x in record["stage_summary"].values()))
    payload = request.SerializeToString(deterministic=True)
    return payload, {**receipt, "sha256": hashlib.sha256(payload).hexdigest(),
                     "delivery": "NOT_REQUESTED"}


def deliver(connection, payload, authorization):
    require(0 < len(payload) <= MAX_BYTES)
    try:
        connection.request("POST", PATH, body=payload, headers={
            "Content-Type": "application/x-protobuf", "Authorization": authorization,
        })
        response = connection.getresponse()
        status = response.status
        mime = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
        body = response.read(65537)
    except (OSError, http.client.HTTPException):
        return {"delivery": "UNKNOWN"}
    if 400 <= status < 500:
        return {"delivery": "REJECTED", "http_status": status}
    if status != 200 or mime != "application/x-protobuf" or len(body) > 65536:
        return {"delivery": "UNKNOWN", "http_status": status}
    try:
        decoded = ExportTraceServiceResponse.FromString(body)
    except DecodeError:
        return {"delivery": "UNKNOWN", "http_status": status}
    partial = decoded.partial_success
    if partial.rejected_spans < 0:
        return {"delivery": "UNKNOWN", "http_status": status}
    if partial.rejected_spans:
        return {"delivery": "PARTIAL", "http_status": status, "rejected_spans": partial.rejected_spans}
    outcome = "ACCEPTED_WITH_WARNING_NOT_VERIFIED" if partial.error_message else "ACCEPTED_NOT_VERIFIED"
    return {"delivery": outcome, "http_status": status}


def basic_auth(instance, token):
    if not re.fullmatch(r"[0-9]{1,20}", instance) or not re.fullmatch(r"[A-Za-z0-9_.+/=-]{16,4096}", token):
        raise ValueError("OTLP_INGEST_CREDENTIAL_REQUIRED")
    return "Basic " + base64.b64encode((instance + ":" + token).encode()).decode("ascii")


def send_https(host, payload, auth):
    connection = http.client.HTTPSConnection(host, timeout=5)
    try:
        return deliver(connection, payload, auth)
    finally:
        connection.close()


def send_configured(payload):
    host = endpoint_host(os.environ.get("REPO_SEARCH_OTLP_ENDPOINT", ""))
    auth = basic_auth(os.environ.get("REPO_SEARCH_OTLP_INSTANCE_ID", ""),
                      os.environ.get("REPO_SEARCH_OTLP_TOKEN", ""))
    return send_https(host, payload, auth)


def keyring_auth():
    # Existing governed Secret Service entry, not a new token or an OAuth reset.
    # This route is bound to the exact documented shared stack and instance.
    try:
        result = subprocess.run(
            ["secret-tool", "lookup", "app", "theseus", "credential",
             "session-search-grafana-otlp"],
            capture_output=True, check=True, timeout=10)
        require(0 < len(result.stdout) <= 8192)
        key, sep, value = result.stdout.decode().strip().partition("=")
        require(key == "Authorization" and sep)
        auth = unquote(value)
        require(auth.startswith("Basic "))
        instance, sep, token = base64.b64decode(auth[6:], validate=True).decode().partition(":")
        require(instance == KEYRING_INSTANCE and sep)
        return basic_auth(instance, token)
    except (ValueError, UnicodeError, OSError, subprocess.SubprocessError):
        # Never propagate a diagnostic containing secret material.
        raise ValueError("KEYRING_OTLP_CREDENTIAL_UNAVAILABLE") from None


def send_keyring(payload):
    return send_https(KEYRING_HOST, payload, keyring_auth())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request_ref")
    parser.add_argument("--send", action="store_true", help="explicit one-shot upload; never retry automatically")
    parser.add_argument("--keyring", action="store_true", help="use existing Theseus shared-stack Secret Service entry")
    args = parser.parse_args()
    if args.keyring and not args.send:
        parser.error("--keyring requires --send")
    state = Path.home() / ".local/state/theseus-repo-search-mcp"
    try:
        payload, receipt = prepare(state, args.request_ref)
        if args.send:
            receipt.update(send_keyring(payload) if args.keyring else send_configured(payload))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, OSError, sqlite3.Error):
        print(json.dumps({"delivery": "BLOCKED", "code": "INVALID_OR_UNAVAILABLE_EXPORT_INPUT"}))
        return 2
    print(json.dumps(receipt, sort_keys=True))
    return 0 if receipt["delivery"] in ("NOT_REQUESTED", "ACCEPTED_NOT_VERIFIED") else 2


if __name__ == "__main__":
    raise SystemExit(main())
