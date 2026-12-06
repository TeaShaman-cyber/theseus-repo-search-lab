"""One bounded GitHub OIDC -> protected Preview -> Entra/ADX acceptance smoke."""

import json
import os
import re
import urllib.parse
import urllib.request
from urllib.error import HTTPError

from preview_rpc import NoRedirect, PreviewRPC

REPOSITORY = "TeaShaman-cyber/theseus-repo-search-lab"
REPOSITORY_ID = "1372814694"
REPOSITORY_OWNER_ID = "279958428"
WORKFLOW_REF = (
    "TeaShaman-cyber/theseus-repo-search-lab/"
    ".github/workflows/repo-search-preview-oidc-smoke.yml@refs/heads/main"
)
OIDC_AUDIENCE = "https://github.com/TeaShaman-cyber"
PREVIEW_URL = (
    "https://theseus-repo-search-preview-o3e73m8nd-semyon-s-nakama.vercel.app/mcp"
)
EXPECTED_REVISION = "5a518ae17d0db704dbf5c13eb2a844508ac506bf"
SOURCE_ID = "theseus-digamma"
QUERY = "lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero"
TRACE_ID = re.compile(r"[0-9a-f]{32}")


class SmokeFailure(RuntimeError):
    """A sanitized, stable failure class for the CI receipt."""


def validate_workflow_context(
    repository, ref, event_name, workflow_ref, repository_id, repository_owner_id
):
    if (
        repository,
        ref,
        event_name,
        workflow_ref,
        repository_id,
        repository_owner_id,
    ) != (
        REPOSITORY,
        "refs/heads/main",
        "workflow_dispatch",
        WORKFLOW_REF,
        REPOSITORY_ID,
        REPOSITORY_OWNER_ID,
    ):
        raise SmokeFailure("WORKFLOW_SCOPE_MISMATCH")


def fetch_github_oidc_token(request_url, request_token, audience=OIDC_AUDIENCE):
    if not isinstance(request_url, str) or not request_url:
        raise SmokeFailure("GITHUB_OIDC_UNAVAILABLE")
    if not isinstance(request_token, str) or not request_token:
        raise SmokeFailure("GITHUB_OIDC_UNAVAILABLE")

    parts = urllib.parse.urlsplit(request_url)
    host = parts.hostname or ""
    if parts.scheme != "https" or not (
        host == "actions.githubusercontent.com"
        or host.endswith(".actions.githubusercontent.com")
    ):
        raise SmokeFailure("GITHUB_OIDC_ENDPOINT_INVALID")
    query = [
        (key, value)
        for key, value in urllib.parse.parse_qsl(parts.query)
        if key != "audience"
    ]
    query.append(("audience", audience))
    url = urllib.parse.urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            parts.path,
            urllib.parse.urlencode(query),
            parts.fragment,
        )
    )
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": "Bearer " + request_token,
            "Accept": "application/json",
        },
    )
    try:
        opener = urllib.request.build_opener(NoRedirect())
        with opener.open(request, timeout=10) as response:
            raw = response.read(65537)
    except Exception as exc:
        raise SmokeFailure("GITHUB_OIDC_TOKEN_REQUEST_FAILED") from exc
    if len(raw) > 65536:
        raise SmokeFailure("GITHUB_OIDC_TOKEN_RESPONSE_TOO_LARGE")
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise SmokeFailure("GITHUB_OIDC_TOKEN_INVALID") from exc
    token = payload.get("value") if isinstance(payload, dict) else None
    if (
        not isinstance(token, str)
        or len(token) > 32768
        or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token)
    ):
        raise SmokeFailure("GITHUB_OIDC_TOKEN_INVALID")
    return token


def verify_anonymous_denial(url=PREVIEW_URL, opener=None):
    opener = opener or urllib.request.build_opener(NoRedirect())
    request = urllib.request.Request(
        url,
        method="POST",
        headers={
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        },
        data=json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "anonymous-guard", "version": "1"},
                },
            }
        ).encode(),
    )
    try:
        with opener.open(request, timeout=12) as response:
            status = getattr(response, "status", None)
            if status is None:
                status = response.getcode()
    except HTTPError as exc:
        status = exc.code
        exc.close()
    except Exception as exc:
        raise SmokeFailure("ANONYMOUS_PROBE_FAILED") from exc
    if status != 302:
        raise SmokeFailure("ANONYMOUS_ACCESS_NOT_BLOCKED")
    return status


def verify_authenticated_preview(client, expected_revision=EXPECTED_REVISION):
    initialized = client.initialize("repo-search-github-oidc-smoke")
    if (
        not isinstance(initialized, dict)
        or initialized.get("protocolVersion") != "2025-11-25"
    ):
        raise SmokeFailure("PREVIEW_INITIALIZE_FAILED")

    listed = client.rpc("tools/list", {})
    tools = listed.get("tools", []) if isinstance(listed, dict) else []
    names = {item.get("name") for item in tools if isinstance(item, dict)}
    if not {"repo_graph_search", "repo_request_get"} <= names:
        raise SmokeFailure("PREVIEW_TOOLSET_MISMATCH")

    graph = client.call(
        "repo_graph_search",
        {
            "source_id": SOURCE_ID,
            "query": QUERY,
            "mode": "evidence",
            "limit": 5,
            "depth": 1,
            "graph_limit": 30,
        },
    )
    if (
        not isinstance(graph, dict)
        or graph.get("graph_status") != "FOUND"
        or not graph.get("graphs")
        or graph.get("graph_unavailable")
        or graph.get("searched_corpora") != 1
        or graph.get("unavailable_corpora") != 0
        or graph.get("journal_status") != "RECORDED"
        or not isinstance(graph.get("request_ref"), str)
        or not graph.get("request_ref")
        or not isinstance(graph.get("trace_id"), str)
        or not TRACE_ID.fullmatch(graph["trace_id"])
    ):
        raise SmokeFailure("PREVIEW_GRAPH_NOT_QUALIFIED")

    result = client.call("repo_request_get", {"request_ref": graph["request_ref"]})
    record = result.get("record") if isinstance(result, dict) else None
    if not isinstance(record, dict):
        raise SmokeFailure("PREVIEW_RECEIPT_MISSING")
    if record.get("cli_revision") != expected_revision:
        raise SmokeFailure("PREVIEW_REVISION_MISMATCH")
    if (
        record.get("trace_id") != graph["trace_id"]
        or record.get("runtime") != "federated-preview"
    ):
        raise SmokeFailure("PREVIEW_RECEIPT_MISMATCH")

    return {
        "status": "VERIFIED",
        "revision": record["cli_revision"],
        "graph_status": graph["graph_status"],
        "searched_corpora": graph["searched_corpora"],
        "unavailable_corpora": graph["unavailable_corpora"],
        "request_ref": graph["request_ref"],
        "trace_id": graph["trace_id"],
    }


def main():
    validate_workflow_context(
        os.environ.get("GITHUB_REPOSITORY", ""),
        os.environ.get("GITHUB_REF", ""),
        os.environ.get("GITHUB_EVENT_NAME", ""),
        os.environ.get("GITHUB_WORKFLOW_REF", ""),
        os.environ.get("GITHUB_REPOSITORY_ID", ""),
        os.environ.get("GITHUB_REPOSITORY_OWNER_ID", ""),
    )
    token = fetch_github_oidc_token(
        os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL", ""),
        os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN", ""),
    )
    print("::add-mask::" + token, flush=True)
    anonymous_status = verify_anonymous_denial()
    receipt = verify_authenticated_preview(PreviewRPC(PREVIEW_URL, token))
    receipt["anonymous_status"] = anonymous_status
    receipt["preview_host"] = urllib.parse.urlsplit(PREVIEW_URL).netloc
    print(json.dumps(receipt, sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except SmokeFailure as exc:
        print(str(exc))
        raise SystemExit(1) from None
