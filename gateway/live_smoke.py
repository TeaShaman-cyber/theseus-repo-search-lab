"""Actual SDK stdio round-trip against the installed governed CLI.

Run only from the authorized workbench with its existing connection profile.
The journal is disposable; the receipt contains no query/source text or notes.
"""
import argparse
import asyncio
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters

from adapter import Journal


async def run(cli, revision):
    with tempfile.TemporaryDirectory(prefix="repo-mcp-smoke-") as tmp:
        journal = Path(tmp) / "events.sqlite"
        server = StdioServerParameters(
            command=sys.executable,
            args=["-c", "from server import serve; from pathlib import Path; import sys; "
                  "serve(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])",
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

            async def call(name, args):
                response = await client.call_tool(name, args)
                if response.is_error or response.structured_content is None:
                    raise ValueError("MCP call failed: " + name)
                return response.structured_content

            async def probe(name, args, cli_args, expected_status=None):
                direct = json.loads(subprocess.check_output([str(cli), "query", *cli_args], timeout=120))
                wrapped = await call(name, args)
                if wrapped["result"] != direct or wrapped["trace_status"] != "RECORDED":
                    raise ValueError("direct result parity or journal mismatch")
                if expected_status is not None and direct["status"] != expected_status:
                    raise ValueError("unexpected retrieval status")
                trace = await call("repo_request_get", {"request_ref": wrapped["request_ref"]})
                if trace["status"] != "FOUND":
                    raise ValueError("missing trace")
                return wrapped, trace["record"]

            _, startup = await probe("repo_startup", {}, ["startup"])
            miss, miss_trace = await probe(
                "repo_search", {"query": "Levenshtein", "source": "openai-edit-distance", "mode": "evidence"},
                ["search", "Levenshtein", "--source", "openai-edit-distance", "--mode", "evidence", "--limit", "5"],
                "UNKNOWN",
            )
            found, found_trace = await probe(
                "repo_context", {"source": "openai-edit-distance", "declaration": "lean:OAI.EditDistortion.cost_triangle"},
                ["context", "openai-edit-distance", "lean:OAI.EditDistortion.cost_triangle", "--depth", "1",
                 "--max-edges", "50", "--token-budget", "4000"], "FOUND",
            )
            _, discovery = await probe(
                "repo_discover", {"query": "Levenshtein", "source": "openai-edit-distance"},
                ["discover", "Levenshtein", "--source", "openai-edit-distance", "--mode", "discovery",
                 "--context-limit", "2"], "UNKNOWN",
            )
            partial, partial_trace = await probe(
                "repo_discover", {"query": "edit distance", "source": "openai-edit-distance", "mode": "evidence"},
                ["discover", "edit distance", "--source", "openai-edit-distance", "--mode", "evidence",
                 "--context-limit", "2"], "DEGRADED")
            if partial_trace["unbound_hits"] != 3 or partial_trace["graph_status"] != "UNAVAILABLE" or {
                    f["code"] for f in partial_trace["graph_failures"]} != {"NO_DECLARATION_ID"}:
                raise ValueError("unbound hit diagnostic mismatch")
            off, off_trace = await probe(
                "repo_search", {"query": "dominator", "mode": "evidence"},
                ["search", "dominator", "--mode", "evidence", "--limit", "5"], "FOUND")
            if (off_trace["searched_corpora"] != 46 or off_trace["unavailable_corpora"] != 0
                    or not off["result"]["hits"]
                    or any(h["source_id"] != "poincare-proof-endpoints" for h in off["result"]["hits"])):
                raise ValueError("off-target canary needs independent reassessment")
            off_feedback = await call("repo_feedback", {
                "baseline_request_ref": off["request_ref"], "failure_class": "OFF_TARGET",
                "outcome": "UNKNOWN",
                "notes": "Synthetic canary intent: CFG dominance. Observed: Ricci-flow integration bounds."})
            if off_feedback["status"] != "RECORDED":
                raise ValueError("off-target feedback failed")
            feedback_args = {"baseline_request_ref": miss["request_ref"], "failure_class": "NO_HIT",
                             "outcome": "IMPROVED", "result_request_ref": found["request_ref"]}
            first = await call("repo_feedback", feedback_args)
            second = await call("repo_feedback", feedback_args)
            read = await call("repo_feedback_get", {"feedback_ref": first["feedback_ref"]})
            if first["status"] != "RECORDED" or second["status"] != "UNCHANGED" or read["status"] != "FOUND":
                raise ValueError("feedback replay/readback mismatch")
            if read["record"]["result_request_ref"] != found["request_ref"]:
                raise ValueError("feedback correlation mismatch")
            review = await call("repo_review", {"limit": 20})
            if ({r["request_ref"] for r in review["problem_requests"]} !=
                    {miss["request_ref"], discovery["request_ref"], partial["request_ref"]}):
                raise ValueError("review request inventory mismatch")
            if {r["failure_class"] for r in review["feedback"]} != {"NO_HIT", "OFF_TARGET"}:
                raise ValueError("review feedback inventory mismatch")
            if any("notes" in r for r in review["feedback"]):
                raise ValueError("private notes leaked into review")
            rejection = await client.call_tool("repo_search", {"query": "--catalog"})
            if not rejection.is_error:
                raise ValueError("option-shaped input not rejected")
        disk = Journal(journal)
        if disk.get("feedback", first["feedback_ref"]) != read["record"]:
            raise ValueError("post-disconnect readback mismatch")
        if b"Levenshtein" in journal.read_bytes():
            raise ValueError("raw query persisted")
        spans = [json.loads(line) for line in (Path(tmp) / "spans.jsonl").read_text().splitlines()]
        for trace in (miss_trace, found_trace, discovery, partial_trace, off_trace):
            matching = [s for s in spans if s["attributes"].get("repo_search.request_ref") == trace["request_ref"]]
            root = next(s for s in matching if s["name"] == "repo_search.request")
            child = next(s for s in matching if s["name"] == "repo_search.cli")
            if root["context"]["trace_id"] != "0x" + trace["trace_id"] or child["parent_id"] != root["context"]["span_id"]:
                raise ValueError("span correlation mismatch")
        if any(word in json.dumps(spans) for word in ("Levenshtein", "Synthetic canary intent", "dominator")):
            raise ValueError("raw query in telemetry")
        return {"status": "PASS", "transport": "stdio", "protocol_mode": "legacy", "tools": names,
                "otel_spans": len(spans), "otel_correlation_verified": True,
                "catalog_sha256": startup["catalog_sha256"], "cli_revision": revision,
                "miss": miss_trace, "recovery": found_trace, "discovery": discovery,
                "partial": partial_trace, "off_target_found": off_trace,
                "feedback": {"first": first["status"], "replay": second["status"],
                             "exact_readback": True, "off_target": off_feedback["status"]}, "direct_parity": 6,
                "invalid_input_rejected": True, "review_verified": True, "raw_query_persisted": False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cli", type=Path, required=True)
    p.add_argument("--revision", required=True)
    args = p.parse_args()
    print(json.dumps(asyncio.run(run(args.cli, args.revision)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
