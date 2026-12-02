"""Deterministic real MCP transport, isolated fixture CLI, restart and trace readback."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_transport_and_private_feedback_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli = root / "fixture-cli"
            cli.write_text("#!" + sys.executable + "\n"
                           "import json,sys\n"
                           "assert sys.argv[1:3] == ['query','search']\n"
                           "print(json.dumps({'status':'UNKNOWN','hits':[],"
                           "'searched_corpora':1,'unavailable_corpora':0}))\n")
            cli.chmod(0o700)
            server = StdioServerParameters(
                command=sys.executable,
                args=["-c", "from server import serve; from pathlib import Path; import sys; "
                      "serve(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])",
                      str(cli), str(root / "events.sqlite"), "a" * 40],
                cwd=str(Path(__file__).resolve().parent))
            async with Client(server, mode="legacy") as client:
                tools = {t.name for t in (await client.list_tools()).tools}
                self.assertEqual(len(tools), 9)
                self.assertIn("repo_review", tools)
                answer = await client.call_tool("repo_search", {"query": "PRIVATE_QUERY"})
                self.assertFalse(answer.is_error)
                ref = answer.structured_content["request_ref"]
                self.assertEqual(answer.structured_content["trace_status"], "RECORDED")
                self.assertEqual(answer.structured_content["result"]["status"], "UNKNOWN")
                args = {"baseline_request_ref": ref, "failure_class": "NO_HIT",
                        "outcome": "UNKNOWN", "notes": "PRIVATE_NOTE"}
                first = await client.call_tool("repo_feedback", args)
                self.assertEqual(first.structured_content["status"], "RECORDED")
                feedback_ref = first.structured_content["feedback_ref"]
                denied = await client.call_tool("repo_search", {"query": "--catalog"})
                self.assertTrue(denied.is_error)
                denied = await client.call_tool("repo_search", {"query": "x", "limit": True})
                self.assertTrue(denied.is_error)
            async with Client(server, mode="auto") as client:
                result = await client.call_tool("repo_feedback_get", {"feedback_ref": feedback_ref})
                self.assertEqual(result.structured_content["record"]["notes"], "PRIVATE_NOTE")
                replay = await client.call_tool("repo_feedback", args)
                self.assertEqual(replay.structured_content["status"], "UNCHANGED")
                review = await client.call_tool("repo_review", {"limit": 1})
                self.assertEqual(review.structured_content["problem_requests"][0]["request_ref"], ref)
                self.assertNotIn("PRIVATE_NOTE", json.dumps(review.structured_content))
            spans = [json.loads(line) for line in (root / "spans.jsonl").read_text().splitlines()]
            roots = [s for s in spans if s["name"] == "repo_search.request"]
            self.assertEqual(len(roots), 1)
            self.assertEqual(roots[0]["attributes"]["repo_search.request_ref"], ref)
            feedback_spans = [s for s in spans if s["name"] == "repo_search.feedback"]
            self.assertEqual(len(feedback_spans), 2)
            self.assertTrue(all(s["attributes"]["repo_search.baseline_request_ref"] == ref
                                and s["attributes"]["repo_search.feedback_ref"] == feedback_ref
                                for s in feedback_spans))
            self.assertNotIn("PRIVATE_QUERY", json.dumps(spans))
            self.assertNotIn("PRIVATE_NOTE", json.dumps(spans))
