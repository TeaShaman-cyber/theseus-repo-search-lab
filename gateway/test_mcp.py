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
                           "import json,sys,time,os\n"
                           "assert os.environ['REPO_SEARCH_STAGE_EVENTS'] == '1'\n"
                           "print('REPO_SEARCH_STAGE_V1 '+json.dumps({'stage':'turso.query',"
                           "'start_unix_ns':time.time_ns(),'duration_ns':0,'outcome':'OK'}),file=sys.stderr)\n"
                           "assert sys.argv[1:3] == ['query','search']\n"
                           "print(json.dumps({'status':'UNKNOWN','hits':[],"
                           "'searched_corpora':1,'unavailable_corpora':0}))\n")
            cli.chmod(0o700)
            server = StdioServerParameters(
                command=sys.executable,
                args=["-c", ("from server import serve; from pathlib import Path; import sys; "
                      "serve(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])"),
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
            backend = [s for s in spans if s["name"] == "repo_search.backend.turso.query"]
            cli_spans = [s for s in spans if s["name"] == "repo_search.cli"]
            self.assertEqual(len(backend), 1)
            self.assertEqual(len(cli_spans), 1)
            self.assertEqual(backend[0]["parent_id"], cli_spans[0]["context"]["span_id"])
            self.assertEqual(backend[0]["context"]["trace_id"], roots[0]["context"]["trace_id"])
            self.assertEqual(backend[0]["attributes"]["repo_search.request_ref"], ref)
            self.assertEqual(review.structured_content["problem_requests"][0]["stage_status"], "OBSERVED")
            self.assertEqual(review.structured_content["problem_requests"][0]["stage_summary"]["turso.query"]["calls"], 1)
            feedback_spans = [s for s in spans if s["name"] == "repo_search.feedback"]
            self.assertEqual(len(feedback_spans), 2)
            self.assertTrue(all(s["attributes"]["repo_search.baseline_request_ref"] == ref
                                and s["attributes"]["repo_search.feedback_ref"] == feedback_ref
                                for s in feedback_spans))
            self.assertNotIn("PRIVATE_QUERY", json.dumps(spans))
            self.assertNotIn("PRIVATE_NOTE", json.dumps(spans))

    async def test_real_transport_rejects_changed_launcher_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli = root / "fixture-cli"
            revision_file = root / "revision"
            revision_file.write_text("a"*40)
            cli.write_text("#!" + sys.executable + "\n"
                           "import json,sys,pathlib\n"
                           "revision = pathlib.Path(__file__).with_name('revision').read_text()\n"
                           "if sys.argv[1:3] == ['query','startup']:\n"
                           " print(json.dumps({'checkout':{'revision':revision,'clean':True,'status':'OBSERVED'}}))\n"
                           "else:\n"
                           " print(json.dumps({'status':'FOUND','hits':[]}))\n")
            cli.chmod(0o700)
            server = StdioServerParameters(
                command=sys.executable,
                args=["-c", ("from server import serve, observe_cli_revision; from pathlib import Path; import sys; "
                             "p=Path(sys.argv[1]); serve(p, Path(sys.argv[2]), sys.argv[3], "
                             "revision_probe=lambda: observe_cli_revision(p))"),
                      str(cli), str(root / "events.sqlite"), "a"*40],
                cwd=str(Path(__file__).resolve().parent))
            async with Client(server, mode="legacy") as client:
                good = await client.call_tool("repo_search", {"query": "x"})
                self.assertEqual(good.structured_content["result"]["status"], "FOUND")
                revision_file.write_text("b"*40)
                bad = await client.call_tool("repo_search", {"query": "x"})
                self.assertEqual(bad.structured_content["result"],
                                 {"status": "UNAVAILABLE", "code": "CLI_REVISION_UNVERIFIED"})
                revision_file.write_text("invalid")
                bad = await client.call_tool("repo_search", {"query": "x"})
                self.assertEqual(bad.structured_content["result"]["status"], "UNAVAILABLE")

    def test_observe_cli_revision_rejects_invalid_dirty_and_unavailable_receipts(self):
        import subprocess
        from unittest.mock import patch

        from server import observe_cli_revision

        good = {"checkout": {"revision": "a"*40, "clean": True, "status": "OBSERVED"}}
        cases = [(good, "a"*40), ({}, None), ([], None),
                 ({"checkout": {**good["checkout"], "clean": False}}, None),
                 ({"checkout": {**good["checkout"], "revision": "invalid"}}, None)]
        for payload, expected in cases:
            with self.subTest(payload=payload), patch("server.subprocess.check_output", return_value=json.dumps(payload)):
                self.assertEqual(observe_cli_revision(Path("/fixture/cli")), expected)
        with patch("server.subprocess.check_output", side_effect=subprocess.TimeoutExpired("private", 20)):
            self.assertIsNone(observe_cli_revision(Path("/fixture/cli")))
