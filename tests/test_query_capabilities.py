import contextlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from theseus_repo_search import cli


class QueryCapabilitiesTests(unittest.TestCase):
    def test_discovery_without_profile_or_backend_access(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(cli, "load_accepted_catalog") as catalog, patch.object(cli, "_turso_client") as turso, patch.object(cli, "_agent_kusto_client") as kusto, patch.object(cli, "_emit") as emit:
            try:
                rc = cli.main(["query", "capabilities"])
            except SystemExit as exc:
                self.fail(f"capability discovery rejected: {exc}")
        self.assertEqual(rc, 0)
        result = emit.call_args.args[0]
        self.assertEqual(result["schema"], "theseus.repo-search.query-capabilities.v1")
        self.assertEqual(result["availability"], "NOT_CHECKED")
        self.assertTrue(result["read_only"])
        catalog.assert_not_called()
        turso.assert_not_called()
        kusto.assert_not_called()
        operations = {op["name"]: op for op in result["operations"]}
        self.assertEqual(set(operations), {"startup", "freshness", "capabilities", "corpora", "search", "search-page", "graph-search", "discover", "reach", "reach-all", "deps", "rdeps", "path", "context", "path-context", "overlap", "rank-branches", "evidence-packet", "select-evidence", "select-proofs"})
        self.assertEqual(result["research_routes"]["discover_structure"], ["discover"])
        self.assertEqual(result["research_routes"]["compare_known_declarations"], ["reach-all", "context"])
        self.assertEqual(operations["graph-search"]["backends"], ["turso", "kusto"])
        self.assertEqual(operations["discover"]["backends"], ["turso", "kusto", "local-duckdb"])
        self.assertEqual(operations["context"]["backends"], ["turso", "local-duckdb"])
        self.assertIn("storage", result["motherduck_role"])

    def test_selection_bounds_discoverable_without_backend(self):
        with patch.object(cli, "_emit") as emit:
            self.assertEqual(cli.main(["query", "capabilities"]), 0)
        op = next(x for x in emit.call_args.args[0]["operations"] if x["name"] == "select-evidence")
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit):
            cli.main(["query", "select-evidence", "--help"])
        for text in (op["description"], " ".join(out.getvalue().split())):
            self.assertIn("exact: 1..12", text)
            self.assertIn("greedy: 1..32", text)
            self.assertIn("1..262144 bytes", text)

    def test_help_exposes_all_research_operations(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as exc:
            cli.main(["query", "--help"])
        self.assertEqual(exc.exception.code, 0)
        help_text = out.getvalue()
        for phrase in ("capabilities", "Discover mathematical structure", "Typed dependency", "Bounded source context", "Compare known declarations"):
            self.assertIn(phrase, help_text)

    def test_each_advertised_example_parses(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(cli, "_emit") as emit:
            try:
                rc = cli.main(["query", "capabilities"])
            except SystemExit as exc:
                self.fail(f"capability discovery rejected: {exc}")
        self.assertEqual(rc, 0)
        for op in emit.call_args.args[0]["operations"]:
            with self.subTest(operation=op["name"]), contextlib.redirect_stdout(io.StringIO()) as help_out, self.assertRaises(SystemExit) as exc:
                cli.main(["query", op["name"], "--help"])
            self.assertEqual(exc.exception.code, 0)
            self.assertIn(op["name"], help_out.getvalue())
            argv = shlex.split(op["example"])
            self.assertEqual(argv[0], "repo-search")
            parsed = cli.build_parser().parse_args(argv[1:])
            self.assertEqual(parsed.operation, op["name"])

    def test_readme_query_examples_cover_advertised_operations(self):
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        parser = cli.build_parser()
        examples = set()
        for block in re.findall(r"^```sh\n(.*?)^```$", readme, re.MULTILINE | re.DOTALL):
            for line in block.splitlines():
                line = line.strip().removesuffix("&&").rstrip()
                if not line.startswith(('"$HOME/.local/bin/repo-search" query ', "./tools/repo-search query ", "repo-search query ")):
                    continue
                args = shlex.split(line)
                self.assertEqual(args[0], "$HOME/.local/bin/repo-search", line)
                parsed = parser.parse_args(args[1:])
                examples.add(parsed.operation)
        advertised = {op["name"] for op in cli.query_capabilities()["operations"]}
        self.assertEqual(examples, advertised)

    def test_readme_batches_stop_on_failed_freshness(self):
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
        blocks = [block for block in re.findall(r"^```sh\n(.*?)^```$", readme, re.MULTILINE | re.DOTALL)
                  if 'query freshness' in block and 'query discover' in block]
        self.assertEqual(len(blocks), 2)
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            launcher = home / ".local/bin/repo-search"
            launcher.parent.mkdir(parents=True)
            launcher.write_text('#!/bin/sh\nprintf "%s\\n" "$2" >> "$HOME/calls"\nif [ "$2" = freshness ]; then exit "$FRESHNESS_RC"; fi\n')
            launcher.chmod(0o700)
            for block in blocks:
                for code in (0, 2, 3):
                    with self.subTest(block=block, code=code):
                        (home / "calls").write_text("")
                        result = subprocess.run(["sh", "-c", block], env={**os.environ, "HOME": directory, "FRESHNESS_RC": str(code)}, capture_output=True, check=False, timeout=10)
                        expected = ["freshness"] if code else [shlex.split(line.strip().removesuffix("&&"))[2] for line in block.splitlines()]
                        self.assertEqual((home / "calls").read_text().splitlines(), expected)
                        self.assertEqual(result.returncode, code)

    def test_offline_json_wire_format(self):
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": "src"}
        result = subprocess.run([sys.executable, "-m", "theseus_repo_search", "query", "capabilities"],
                                env=env, check=True, capture_output=True, text=True, timeout=10)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["schema"], "theseus.repo-search.query-capabilities.v1")
        self.assertEqual(result.stderr, "")
