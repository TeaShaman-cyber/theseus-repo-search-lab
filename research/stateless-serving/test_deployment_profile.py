"""Regression witnesses for the three deployment drifts in #465."""
import json
import tempfile
import unittest
from pathlib import Path

from deployment_profile import preview_command, verify_gce_paths

REV = "a" * 40
PROJECT = {"projectId": "prj_kga4gqAjmoGLE2FCDjnVAvLzHqro",
           "orgId": "team_3sFOXp5V5U43gViffB3RIeiu",
           "projectName": "theseus-repo-search-preview"}
SELECTORS = {
    "REPO_SEARCH_CLIENT_AUTH": "oauth",
    "REPO_SEARCH_OAUTH_ISSUER": "https://theseus-repo-search-mcp-semyon-s-nakama.vercel.app",
    "REPO_SEARCH_OAUTH_LOGIN_ORIGIN": "https://theseus-repo-search-login-semyon-s-nakama.vercel.app",
    "REPO_SEARCH_LEXICAL_BACKEND": "postgres",
    "REPO_SEARCH_POSTGRES_PROFILE": "gce-https",
    "REPO_SEARCH_GRAPH_BACKEND": "layerbase",
}


class DeploymentProfileTests(unittest.TestCase):
    def stage(self, root):
        for name in (".vercel", "journal", "canary"):
            (root / name).mkdir()
        for name in ("app.py", "canary/accepted-corpora.json", "canary/gce_catalog_routes.json"):
            (root / name).touch()
        (root / ".vercel/project.json").write_text(json.dumps(PROJECT))
        (root / "journal/revision.txt").write_text(REV + "\n")
        (root / "vercel.json").write_text(json.dumps({
            "framework": "python", "regions": ["fra1"],
            "functions": {"app.py": {"maxDuration": 60,
                                    "includeFiles": "{bundle,bin,src,scripts,canary,journal,graphs}/**"}},
        }))
        return root

    def test_preview_plan_keeps_all_six_selectors_and_existing_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = preview_command(self.stage(Path(tmp)), REV)
        env = dict(args[i+1].split("=", 1) for i, a in enumerate(args) if a == "--env")
        self.assertEqual(env, SELECTORS)
        self.assertEqual(args[0], "/home/exedev/.local/bin/vercel")
        self.assertEqual(args[args.index("--environment")+1], "preview")
        self.assertEqual(args[args.index("--scope")+1], "semyon-s-nakama")
        self.assertNotIn("--prod", args)
        self.assertNotIn("--create-if-missing", args)
        self.assertIn("gitCommitSha=" + REV, args)

    def test_rejects_unlinked_or_wrong_project_and_wrong_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.stage(Path(tmp))
            with self.assertRaises(ValueError):
                preview_command(root, "b"*40)
            (root / ".vercel/project.json").write_text(json.dumps({**PROJECT, "projectId": "wrong"}))
            with self.assertRaises(ValueError):
                preview_command(root, REV)
            (root / ".vercel/project.json").unlink()
            with self.assertRaises(ValueError):
                preview_command(root, REV)

    def test_rejects_wrong_region_or_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.stage(Path(tmp))
            p = root / "vercel.json"
            doc = json.loads(p.read_text())
            wrong_region = json.loads(json.dumps(doc))
            wrong_region["regions"] = ["iad1"]
            doc["functions"]["app.py"]["maxDuration"] = 30
            for invalid in (doc, wrong_region):
                with self.subTest(envelope=invalid):
                    p.write_text(json.dumps(invalid))
                    with self.assertRaises(ValueError):
                        preview_command(root, REV)

    def test_gce_entrypoint_and_import_paths_must_agree(self):
        code = "/opt/theseus-repo-reserve/releases/" + REV + "/code"
        envfile = "/etc/theseus-repo-reserve/catalog-reader-" + REV[:7] + ".env"
        entry = code + "/research/stateless-serving/reserve_api.py"
        paths = ":".join([code, code+"/src", code+"/research/stateless-serving",
                          "/opt/theseus-repo-reserve/runtime/site"])
        verify_gce_paths(REV, entry, paths, envfile)
        with self.assertRaises(ValueError):
            verify_gce_paths(REV, entry, paths.replace(REV, "b"*40), envfile)
        with self.assertRaises(ValueError):
            verify_gce_paths(REV, entry.replace(REV, "b"*40), paths, envfile)
        with self.assertRaises(ValueError):
            verify_gce_paths(REV, entry, paths, envfile.replace(REV[:7], "bbbbbbb"))

    def test_incomplete_stage_or_local_graph_bundle_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.stage(Path(tmp))
            (root / "graphs").mkdir()
            with self.assertRaises(ValueError):
                preview_command(root, REV)
            (root / "graphs").rmdir()
            (root / "canary/gce_catalog_routes.json").unlink()
            with self.assertRaises(ValueError):
                preview_command(root, REV)

    def test_gce_rejects_mixed_release_paths(self):
        code = "/opt/theseus-repo-reserve/releases/" + REV + "/code"
        entry = code + "/research/stateless-serving/reserve_api.py"
        paths = ":".join([code, code+"/src", code+"/research/stateless-serving",
                          code.replace(REV, "b"*40)+"/src"])
        with self.assertRaises(ValueError):
            verify_gce_paths(REV, entry, paths,
                             "/etc/theseus-repo-reserve/catalog-reader-" + REV[:7] + ".env")

    def test_preview_plan_cannot_choose_an_arbitrary_executable(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from unittest.mock import patch

        from deployment_profile import main

        with tempfile.TemporaryDirectory() as tmp:
            root = self.stage(Path(tmp))
            args = ["deployment_profile", "preview", "--stage", str(root),
                    "--revision", REV, "--vercel", "/untrusted/program"]
            with patch("sys.argv", args), patch("deployment_profile.subprocess.run") as launch:
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    main()
                launch.assert_not_called()

    def test_preview_cli_is_plan_only(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from unittest.mock import patch

        from deployment_profile import main

        with tempfile.TemporaryDirectory() as tmp:
            root = self.stage(Path(tmp))
            args = ["deployment_profile", "preview", "--stage", str(root), "--revision", REV]
            out = StringIO()
            with patch("sys.argv", args), patch("deployment_profile.subprocess.run") as launch:
                with redirect_stdout(out):
                    main()
                launch.assert_not_called()
            self.assertEqual(json.loads(out.getvalue())["status"], "PLAN_ONLY")
            with patch("sys.argv", [*args, "--deploy"]), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                main()

    def test_live_reader_accepts_only_complete_expected_environment_files(self):
        from unittest.mock import patch

        from deployment_profile import verify_live_gce

        code = "/opt/theseus-repo-reserve/releases/" + REV + "/code"
        envfile = "/etc/theseus-repo-reserve/catalog-reader-" + REV[:7] + ".env"
        entry = code + "/research/stateless-serving/reserve_api.py"
        paths = ":".join([code, code+"/src", code+"/research/stateless-serving"])
        state = ("MainPID=123\nActiveState=active\nSubState=running\n"
                 "EnvironmentFiles=/etc/theseus-repo-reserve/reader.env (ignore_errors=no)\n"
                 f"EnvironmentFiles={envfile} (ignore_errors=no)\n")

        def proc_bytes(path):
            if path.name == "cmdline":
                return b"python\0" + entry.encode() + b"\0"
            if path.name == "environ":
                return b"PYTHONPATH=" + paths.encode() + b"\0"
            raise AssertionError(path.name)

        with patch("deployment_profile.Path.read_bytes", autospec=True, side_effect=proc_bytes):
            with patch("deployment_profile.service_state", return_value=state):
                self.assertEqual(verify_live_gce(REV),
                                 {"status": "PATHS_VERIFIED", "revision": REV, "pid": 123})
            invalid = (state.replace(envfile, envfile + ".bak"),
                       state.replace("ActiveState=active", "ActiveState=failed"),
                       state.replace("MainPID=123", "MainPID=0"),
                       state.replace("ignore_errors=no", "ignore_errors=yes"),
                       state + "EnvironmentFiles=/tmp/unexpected.env (ignore_errors=no)\n",
                       state.replace("SubState=running", "SubState=exited"))
            for value in invalid:
                with (self.subTest(state=value), patch("deployment_profile.service_state", return_value=value),
                      self.assertRaises(ValueError)):
                    verify_live_gce(REV)
            with (patch("deployment_profile.service_state", side_effect=[state, state.replace("MainPID=123", "MainPID=124")]),
                  self.assertRaises(ValueError)):
                verify_live_gce(REV)

    def test_exact_revision_is_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.stage(Path(tmp))
            for invalid in ("a"*7, "A"*40, "g"*40):
                with self.subTest(revision=invalid):
                    with self.assertRaisesRegex(ValueError, "exact commit required"):
                        preview_command(root, invalid)
                    with self.assertRaisesRegex(ValueError, "exact commit required"):
                        verify_gce_paths(invalid, "", "", "")

    def test_live_reader_rejects_missing_or_ambiguous_process_identity(self):
        from unittest.mock import patch

        from deployment_profile import verify_live_gce

        code = "/opt/theseus-repo-reserve/releases/" + REV + "/code"
        envfile = "/etc/theseus-repo-reserve/catalog-reader-" + REV[:7] + ".env"
        entry = (code + "/research/stateless-serving/reserve_api.py").encode() + b"\0"
        path = ("PYTHONPATH=" + ":".join([code, code+"/src", code+"/research/stateless-serving"])).encode() + b"\0"
        state = ("MainPID=123\nActiveState=active\nSubState=running\n"
                 "EnvironmentFiles=/etc/theseus-repo-reserve/reader.env (ignore_errors=no)\n"
                 f"EnvironmentFiles={envfile} (ignore_errors=no)\n")
        for cmdline, environ in ((b"python\0", path), (entry*2, path),
                                 (entry, b""), (entry, path*2)):
            with (self.subTest(cmdline=cmdline, environ=environ),
                  patch("deployment_profile.service_state", return_value=state),
                  patch("deployment_profile.Path.read_bytes", side_effect=[cmdline, environ]),
                  self.assertRaisesRegex(ValueError, "runtime identity incomplete")):
                verify_live_gce(REV)
