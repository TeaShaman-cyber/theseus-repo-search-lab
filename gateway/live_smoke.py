"""Actual SDK stdio round-trip against the installed governed CLI.

Run only from the authorized workbench with its existing connection profile.
The journal is disposable; the receipt contains no query/source text or notes.
"""
import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from adapter import Journal
from mcp import Client
from mcp.client.stdio import StdioServerParameters


async def call(client, name, args):
    response = await client.call_tool(name, args)
    if response.is_error or response.structured_content is None:
        raise ValueError("MCP call failed: " + name)
    return response.structured_content


async def direct_query(cli, args):
    process = await asyncio.create_subprocess_exec(
        str(cli), "query", *args, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=120)
    except TimeoutError:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode != 0:
        raise ValueError("direct CLI query failed")
    return json.loads(stdout)


async def probe(client, cli, name, args, cli_args, expected_status=None):
    direct = await direct_query(cli, cli_args)
    wrapped = await call(client, name, args)
    if wrapped["result"] != direct or wrapped["trace_status"] != "RECORDED":
        raise ValueError("direct result parity or journal mismatch")
    if expected_status is not None and direct["status"] != expected_status:
        raise ValueError("unexpected retrieval status")
    trace = await call(client, "repo_request_get", {"request_ref": wrapped["request_ref"]})
    if trace["status"] != "FOUND":
        raise ValueError("missing trace")
    return wrapped, trace["record"]


async def retrieval_cases(client, cli):
    cases = {
        "startup": ("repo_startup", {}, ["startup"], None),
        "miss": ("repo_search", {"query": "Levenshtein", "source": "openai-edit-distance", "mode": "evidence"},
                 ["search", "Levenshtein", "--source", "openai-edit-distance", "--mode", "evidence", "--limit", "5"], "UNKNOWN"),
        "recovery": ("repo_context", {"source": "openai-edit-distance", "declaration": "lean:OAI.EditDistortion.cost_triangle"},
                     ["context", "openai-edit-distance", "lean:OAI.EditDistortion.cost_triangle", "--depth", "1",
                      "--max-edges", "50", "--token-budget", "4000"], "FOUND"),
        "structural": ("repo_discover", {"query": "cost_triangle", "source": "openai-edit-distance"},
                       ["discover", "cost_triangle", "--source", "openai-edit-distance", "--mode", "discovery",
                        "--context-limit", "2"], "FOUND"),
        "discovery": ("repo_discover", {"query": "Levenshtein", "source": "openai-edit-distance"},
                      ["discover", "Levenshtein", "--source", "openai-edit-distance", "--mode", "discovery",
                       "--context-limit", "2"], "UNKNOWN"),
        "partial": ("repo_discover", {"query": "edit distance", "source": "openai-edit-distance", "mode": "evidence"},
                    ["discover", "edit distance", "--source", "openai-edit-distance", "--mode", "evidence",
                     "--context-limit", "2"], "DEGRADED"),
        "off_target_found": ("repo_search", {"query": "dominator", "mode": "evidence"},
                             ["search", "dominator", "--mode", "evidence", "--limit", "5"], "FOUND"),
    }
    replies = {}
    traces = {}
    for key, args in cases.items():
        replies[key], traces[key] = await probe(client, cli, *args)
    partial = traces["partial"]
    if partial["unbound_hits"] != 3 or partial["graph_status"] != "UNAVAILABLE" or {
            f["code"] for f in partial["graph_failures"]} != {"NO_DECLARATION_ID"}:
        raise ValueError("unbound hit diagnostic mismatch")
    off = traces["off_target_found"]
    hits = replies["off_target_found"]["result"]["hits"]
    if (off["searched_corpora"] != 46 or off["unavailable_corpora"] != 0
            or not hits or any(h["source_id"] != "poincare-proof-endpoints" for h in hits)):
        raise ValueError("off-target canary needs independent reassessment")
    return replies, traces


async def record_feedback(client, replies):
    off = await call(client, "repo_feedback", {
        "baseline_request_ref": replies["off_target_found"]["request_ref"], "failure_class": "OFF_TARGET",
        "outcome": "UNKNOWN",
        "notes": "Synthetic canary intent: CFG dominance. Observed: Ricci-flow integration bounds."})
    if off["status"] != "RECORDED":
        raise ValueError("off-target feedback failed")
    args = {"baseline_request_ref": replies["miss"]["request_ref"], "failure_class": "NO_HIT",
            "outcome": "IMPROVED", "result_request_ref": replies["recovery"]["request_ref"]}
    first = await call(client, "repo_feedback", args)
    second = await call(client, "repo_feedback", args)
    read = await call(client, "repo_feedback_get", {"feedback_ref": first["feedback_ref"]})
    if first["status"] != "RECORDED" or second["status"] != "UNCHANGED" or read["status"] != "FOUND":
        raise ValueError("feedback replay/readback mismatch")
    if read["record"]["result_request_ref"] != replies["recovery"]["request_ref"]:
        raise ValueError("feedback correlation mismatch")
    return first, second, read, off


async def verify_review(client, replies):
    review = await call(client, "repo_review", {"limit": 20})
    if ({r["request_ref"] for r in review["problem_requests"]} !=
            {replies[key]["request_ref"] for key in ("miss", "discovery", "partial")}):
        raise ValueError("review request inventory mismatch")
    if {r["failure_class"] for r in review["feedback"]} != {"NO_HIT", "OFF_TARGET"}:
        raise ValueError("review feedback inventory mismatch")
    if any("notes" in r for r in review["feedback"]):
        raise ValueError("private notes leaked into review")
    rejection = await client.call_tool("repo_search", {"query": "--catalog"})
    if not rejection.is_error:
        raise ValueError("option-shaped input not rejected")


def verify_persisted(journal, traces, first, read):
    disk = Journal(journal)
    if disk.get("feedback", first["feedback_ref"]) != read["record"]:
        raise ValueError("post-disconnect readback mismatch")
    if b"Levenshtein" in journal.read_bytes():
        raise ValueError("raw query persisted")
    spans = [json.loads(line) for line in (journal.parent / "spans.jsonl").read_text().splitlines()]
    for key in ("miss", "recovery", "discovery", "partial", "off_target_found", "structural"):
        trace = traces[key]
        matching = [s for s in spans if s["attributes"].get("repo_search.request_ref") == trace["request_ref"]]
        root = next(s for s in matching if s["name"] == "repo_search.request")
        child = next(s for s in matching if s["name"] == "repo_search.cli")
        if root["context"]["trace_id"] != "0x" + trace["trace_id"] or child["parent_id"] != root["context"]["span_id"]:
            raise ValueError("span correlation mismatch")
    verify_backend_spans(spans, traces["structural"])
    if any(word in json.dumps(spans) for word in ("Levenshtein", "Synthetic canary intent", "dominator")):
        raise ValueError("raw query in telemetry")
    return len(spans)


def verify_backend_spans(spans, trace):
    matching = [s for s in spans if s["attributes"].get("repo_search.request_ref") == trace["request_ref"]]
    parent = next(s for s in matching if s["name"] == "repo_search.cli")
    stages = [s for s in matching if s["name"].startswith("repo_search.backend.")]
    summary = trace["stage_summary"]
    required = {"turso.connect", "turso.query", "kusto.connect", "kusto.query", "graph.cache", "duckdb.query"}
    if trace["stage_status"] != "OBSERVED" or not required <= set(summary):
        raise ValueError("real backend observations missing")
    if len(stages) != sum(r["calls"] for r in summary.values()):
        raise ValueError("stage count mismatch")
    for span in stages:
        if span["parent_id"] != parent["context"]["span_id"] or span["context"]["trace_id"] != parent["context"]["trace_id"]:
            raise ValueError("backend span correlation mismatch")


async def run(cli, revision):
    with tempfile.TemporaryDirectory(prefix="repo-mcp-smoke-") as tmp:
        journal = Path(tmp) / "events.sqlite"
        server = StdioServerParameters(
            command=sys.executable,
            args=["-c", ("from server import serve; from pathlib import Path; import sys; "
                  "serve(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])"),
                  str(cli), str(journal), revision],
            cwd=str(Path(__file__).resolve().parent),
        )
        async with Client(server, read_timeout_seconds=150, mode="legacy") as client:
            tools = await client.list_tools()
            names = sorted(t.name for t in tools.tools)
            expected = sorted(("repo_startup", "repo_corpora", "repo_search", "repo_discover",
                               "repo_context", "repo_request_get", "repo_feedback", "repo_feedback_get", "repo_review"))
            if names != expected:
                raise ValueError("tool surface mismatch")
            replies, traces = await retrieval_cases(client, cli)
            first, second, read, off = await record_feedback(client, replies)
            await verify_review(client, replies)
        span_count = verify_persisted(journal, traces, first, read)
        return {"status": "PASS", "transport": "stdio", "protocol_mode": "legacy", "tools": names,
                "otel_spans": span_count, "otel_correlation_verified": True,
                "catalog_sha256": traces["startup"]["catalog_sha256"], "cli_revision": revision,
                **{key: traces[key] for key in ("miss", "recovery", "discovery", "partial", "off_target_found", "structural")},
                "feedback": {"first": first["status"], "replay": second["status"],
                             "exact_readback": True, "off_target": off["status"]}, "direct_parity": 7, "backend_correlation_verified": True,
                "invalid_input_rejected": True, "review_verified": True, "raw_query_persisted": False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cli", type=Path, required=True)
    p.add_argument("--revision", required=True)
    args = p.parse_args()
    print(json.dumps(asyncio.run(run(args.cli, args.revision)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
