"""Read-only, point-in-time CLI freshness relative to canonical GitHub main."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from .accepted_catalog import (
    AcceptedCatalog,
    accepted_catalog_sha256,
    parse_accepted_catalog,
)
from .json_contract import strict_json_loads

CANONICAL_REMOTE = "https://github.com/TeaShaman-cyber/theseus-repo-search-lab.git"
MAIN_REF = "refs/heads/main"
CATALOG_PATH = "producer/accepted-corpora.json"
SHA = re.compile(r"[0-9a-f]{40}")


def git_read(root: Path, *args: str) -> str | None:
    """Bounded, noninteractive observation; never expose raw Git diagnostics."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    try:
        return subprocess.check_output(
            ["git", "--no-optional-locks", "-C", str(root), *args],
            env=env, stderr=subprocess.DEVNULL, text=True, timeout=15,
        ).strip()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return None


def checkout_identity(root: Path) -> dict[str, object]:
    """Describe the executing source checkout, not the caller's working directory."""
    unknown: dict[str, object] = {"revision": None, "clean": None, "status": "UNKNOWN"}
    top = git_read(root, "rev-parse", "--show-toplevel")
    if top is None or Path(top).resolve() != root.resolve():
        return unknown
    revision = git_read(root, "rev-parse", "HEAD")
    if revision is None or not SHA.fullmatch(revision):
        return unknown
    status = git_read(root, "status", "--porcelain", "--untracked-files=all")
    if status is None or git_read(root, "rev-parse", "HEAD") != revision:
        return unknown
    return {"revision": revision, "clean": not status, "status": "OBSERVED"}


def remote_main(root: Path) -> str | None:
    result = git_read(root, "ls-remote", "--exit-code", CANONICAL_REMOTE, MAIN_REF)
    if result is None:
        return None
    match = re.fullmatch(r"([0-9a-f]{40})\trefs/heads/main", result)
    return match[1] if match else None


def catalog_at_revision(root: Path, revision: str) -> str | None:
    if not SHA.fullmatch(revision):
        return None
    content = git_read(root, "show", f"{revision}:{CATALOG_PATH}")
    if content is None:
        return None
    try:
        return accepted_catalog_sha256(parse_accepted_catalog(strict_json_loads(content)))
    except (TypeError, ValueError):
        return None


def freshness_status(checkout, expected, actual_catalog, expected_catalog, final_checkout):
    if checkout != final_checkout or checkout["status"] != "OBSERVED":
        return "UNKNOWN", "CHECKOUT_UNVERIFIED"
    if checkout["clean"] is not True:
        return "STALE", "DIRTY_CHECKOUT"
    if expected is None:
        return "UNKNOWN", "CANONICAL_MAIN_UNAVAILABLE"
    if checkout["revision"] != expected:
        return "STALE", "REVISION_MISMATCH"
    if actual_catalog is None or expected_catalog is None:
        return "UNKNOWN", "CATALOG_UNVERIFIED"
    if actual_catalog != expected_catalog:
        return "STALE", "CATALOG_MISMATCH"
    return "CURRENT", "EXACT_REVISION_AND_CATALOG"


def freshness_report(root: Path, catalog: AcceptedCatalog | None) -> dict[str, object]:
    checkout = checkout_identity(root)
    expected = remote_main(root) if checkout["status"] == "OBSERVED" else None
    expected_catalog = catalog_at_revision(root, expected) if expected is not None else None
    actual_catalog = accepted_catalog_sha256(catalog) if catalog is not None else None
    final_checkout = checkout_identity(root)
    status, reason = freshness_status(checkout, expected, actual_catalog, expected_catalog, final_checkout)
    return {
        "schema": "theseus.repo-search.workbench-freshness.v1",
        "status": status, "reason": reason, "availability": "NOT_CHECKED",
        "checkout": final_checkout, "expected_revision": expected,
        "catalog_sha256": actual_catalog, "expected_catalog_sha256": expected_catalog,
        "accepted": len(catalog.corpora) if catalog is not None else None,
        "graph_backend": "local-duckdb for split entries; turso for full entries; kusto for reachability",
    }
