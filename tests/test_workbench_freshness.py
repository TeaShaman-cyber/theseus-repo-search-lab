import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from theseus_repo_search import cli
from theseus_repo_search.accepted_catalog import (
    accepted_catalog_sha256,
    load_accepted_catalog,
)


class WorkbenchFreshnessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "producer/accepted-corpora.json"
        self.path.parent.mkdir()
        original = Path(__file__).resolve().parents[1] / "producer/accepted-corpora.json"
        self.path.write_bytes(original.read_bytes())
        self.git("init", "-q")
        self.git("add", ".")
        self.commit("baseline")
        self.old = self.git("rev-parse", "HEAD")
        self.catalog = load_accepted_catalog(self.path)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args], text=True,
                                       stderr=subprocess.DEVNULL).strip()

    def commit(self, msg):
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "-qm", msg)

    def report(self, remote):
        from theseus_repo_search.workbench_freshness import freshness_report
        with patch("theseus_repo_search.workbench_freshness.remote_main", return_value=remote):
            return freshness_report(self.root, self.catalog)

    def test_exact_head_and_catalog_are_current_not_health(self):
        r = self.report(self.old)
        self.assertEqual(r["status"], "CURRENT")
        self.assertEqual(r["checkout"]["revision"], self.old)
        self.assertEqual(r["expected_catalog_sha256"], accepted_catalog_sha256(self.catalog))
        self.assertEqual(r["availability"], "NOT_CHECKED")

    def test_old_code_even_with_same_catalog_is_stale(self):
        (self.root / "next.txt").write_text("new code")
        self.git("add", ".")
        self.commit("next")
        newer = self.git("rev-parse", "HEAD")
        self.git("checkout", "--detach", self.old)
        self.assertEqual(self.report(newer)["status"], "STALE")

    def test_selected_catalog_override_and_dirty_tree_are_not_current(self):
        from theseus_repo_search.workbench_freshness import freshness_report
        data = json.loads(self.path.read_text())
        data["corpora"] = data["corpora"][:-1]
        alternate = self.root.parent / (self.root.name + ".json")
        self.addCleanup(alternate.unlink, missing_ok=True)
        alternate.write_text(json.dumps(data))
        with patch("theseus_repo_search.workbench_freshness.remote_main", return_value=self.old):
            self.assertEqual(freshness_report(self.root, load_accepted_catalog(alternate))["status"], "STALE")
        (self.root / "untracked.py").write_text("untracked")
        self.assertEqual(self.report(self.old)["status"], "STALE")

    def test_unavailable_remote_and_unknown_local_commit_do_not_claim_current(self):
        self.assertEqual(self.report(None)["status"], "UNKNOWN")
        self.assertEqual(self.report("f" * 40)["status"], "STALE")
        from theseus_repo_search.workbench_freshness import freshness_report
        self.assertEqual(freshness_report(self.root / "producer", self.catalog)["status"], "UNKNOWN")

    def test_cli_freshness_is_explicit_and_nonzero_on_stale(self):
        with (
            patch.object(cli, "load_accepted_catalog", return_value=self.catalog),
            patch.object(cli, "freshness_report", return_value={"status": "STALE"}) as report,
            patch.object(cli, "_emit") as emit,
            patch.object(cli, "_turso_client") as turso,
        ):
            rc = cli.main(["query", "--catalog", str(self.path), "freshness"])
        self.assertNotEqual(rc, 0)
        self.assertEqual(emit.call_args.args[0]["status"], "STALE")
        report.assert_called_once()
        turso.assert_not_called()

    def test_remote_observation_requires_exact_main_ref(self):
        from theseus_repo_search.workbench_freshness import (
            CANONICAL_REMOTE,
            MAIN_REF,
            remote_main,
        )
        for output, expected in ((None, None), ("bad", None), (self.old+"\trefs/heads/other", None),
                                 (self.old+"\trefs/heads/main", self.old)):
            with self.subTest(output=output), patch(
                "theseus_repo_search.workbench_freshness.git_read", return_value=output
            ) as read:
                self.assertEqual(remote_main(self.root), expected)
                read.assert_called_once_with(self.root, "ls-remote", "--exit-code", CANONICAL_REMOTE, MAIN_REF)

    def test_checkout_change_during_check_cannot_be_current(self):
        from theseus_repo_search.workbench_freshness import (
            checkout_identity,
            freshness_report,
        )
        original = checkout_identity(self.root)
        with (
            patch("theseus_repo_search.workbench_freshness.checkout_identity",
                  side_effect=[original, {**original, "revision": "b"*40}]),
            patch("theseus_repo_search.workbench_freshness.remote_main", return_value=self.old),
        ):
            self.assertEqual(freshness_report(self.root, self.catalog)["reason"], "CHECKOUT_UNVERIFIED")

    def test_invalid_or_missing_expected_catalog_is_unknown(self):
        from theseus_repo_search.workbench_freshness import freshness_report
        self.path.write_text("{}")
        self.git("add", ".")
        self.commit("invalid catalog")
        with patch("theseus_repo_search.workbench_freshness.remote_main", return_value=self.git("rev-parse", "HEAD")):
            r = freshness_report(self.root, self.catalog)
        self.assertEqual(r["status"], "UNKNOWN")
        self.assertEqual(r["reason"], "CATALOG_UNVERIFIED")
        with patch("theseus_repo_search.workbench_freshness.remote_main", return_value=self.git("rev-parse", "HEAD")):
            self.assertEqual(freshness_report(self.root, None)["status"], "UNKNOWN")

    def test_current_cli_success_does_not_connect_to_backends(self):
        with (
            patch.object(cli, "load_accepted_catalog", return_value=self.catalog),
            patch.object(cli, "freshness_report", return_value={"status": "CURRENT"}),
            patch.object(cli, "_emit") as emit,
            patch.object(cli, "_turso_client") as turso,
            patch.object(cli, "_agent_kusto_client") as kusto,
        ):
            self.assertEqual(cli.main(["query", "--catalog", str(self.path), "freshness"]), 0)
        self.assertEqual(emit.call_args.args[0]["status"], "CURRENT")
        turso.assert_not_called()
        kusto.assert_not_called()
