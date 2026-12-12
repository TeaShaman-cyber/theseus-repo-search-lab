"""Local operator route to the same pinned read-only PostgreSQL gateway."""
from __future__ import annotations

import json
import subprocess
from contextlib import contextmanager

from runtime_postgres import build_reader, connection_options

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.query_stage_events import measured


@measured("postgres.resolve")
def reader_options(env, *, run=subprocess.run):
    selected = env.get("REPO_SEARCH_POSTGRES_PROFILE", "neon")
    if selected == "gce-local":
        if (any(key.startswith(("PG", "REPO_SEARCH_POSTGRES_READ_DSN")) for key in env)
                or "REPO_SEARCH_NEON_CLI_PROFILE" in env):
            raise RepoSearchError("BLOCKED_QUERY_PROFILE", "mixed local PostgreSQL configuration")
        return {"host": "/var/run/postgresql", "port": 5432, "dbname": "repo_search",
                "user": "repo_search_reader", "sslmode": "disable"}
    if selected != "neon":
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "unknown PostgreSQL reader profile")
    from shard_plan import shard_config

    config = shard_config("01")
    uri = env.get("REPO_SEARCH_POSTGRES_READ_DSN")
    profile = env.get("REPO_SEARCH_NEON_CLI_PROFILE")
    if not uri:
        if not profile:
            raise RepoSearchError("UNAVAILABLE_POSTGRES_AUTH", "configure an existing workbench reader profile")
        # No arbitrary caller endpoint or role. The CLI's existing OS-keyring
        # credential remains with the operator; only the fixed reader URI enters
        # process memory. No stdout/stderr from the provider is propagated.
        if profile != "theseus-monitoring-admin":
            raise RepoSearchError("BLOCKED_QUERY_PROFILE", "unrecognized workbench Neon profile")
        try:
            result = run(["theseus-run", "neon", "--profile", profile, "api",
                          "/projects/" + config["project_id"] + "/connection_uri",
                          "-Q", "branch_id=" + config["branch_id"],
                          "-Q", "database_name=repo_search", "-Q", "role_name=repo_search_reader",
                          "-Q", "pooled=false", "--output", "json"],
                         check=True, capture_output=True, timeout=20)
            if len(result.stdout) > 8192:
                raise ValueError("oversized response")
            payload = json.loads(result.stdout)
            if not isinstance(payload, dict) or set(payload) != {"uri"} or not isinstance(payload["uri"], str):
                raise ValueError("invalid response")
            uri = payload["uri"]
        except (OSError, subprocess.SubprocessError, ValueError, TypeError):
            raise RepoSearchError("UNAVAILABLE_POSTGRES_AUTH", "workbench reader resolution failed") from None
    options = connection_options(uri)
    if (options["host"], options["dbname"], options["user"]) != (
            config["host"], "repo_search", "repo_search_reader"):
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "workbench reader identity mismatch")
    return options


def configured_workbench_postgres(catalog, env):
    if env.get("REPO_SEARCH_POSTGRES_PROFILE") == "gce-https":
        from gce_catalog import configured_catalog_reader

        return configured_catalog_reader(catalog, env)
    return build_reader(catalog, reader_options(env))


@contextmanager
def workbench_graph_connection(item, search):
    """Reuse the fixed governed Layerbase target and bounded graph reader."""
    from layerbase_intake import connect
    from remote_frontier import RemoteGraphConnection

    with connect() as conn:
        yield RemoteGraphConnection(search, item, lambda sql, params: conn.execute(sql, params).fetchall(),
                                    graph_backend="layerbase")
