"""Preserve the locked journal dependency selection without a real build."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stage_preview import (
    journal_driver_requirements,
    main,
    stage_catalog,
    stage_journal,
)


class JournalDriverRequirementsTests(unittest.TestCase):
    def test_exact_pins_and_hash_continuations_are_preserved(self):
        selected = (
            "psycopg==3.2.9 \\\n"
            "    --hash=sha256:fixture\n"
            "psycopg-binary==3.2.9 \\\n"
            "    --hash=sha256:binary\n"
            "certifi==2026.1.1\n"
        )
        exported = "# fixture\ntyping-extensions==4.15.0\n" + selected + "unrelated==1.0\n"
        self.assertEqual(journal_driver_requirements(exported), selected)

    def test_empty_or_unrelated_export_has_no_selected_pins(self):
        self.assertEqual(journal_driver_requirements("# fixture\nother==1.0\n"), "")

    def test_journal_stage_preserves_exact_source_and_lock_bytes(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            requirements = out / "requirements.txt"
            requirements.write_text("existing==1.0\n")
            with patch("stage_preview.subprocess.check_output", return_value="psycopg==3.2.9\n"):
                stage_journal(root, out, "a" * 40)
            self.assertEqual(requirements.read_text(), "existing==1.0\npsycopg==3.2.9\n")
            self.assertEqual((out / "journal/revision.txt").read_text(), "a" * 40 + "\n")
            for name in ("postgres_journal.py", "runtime_journal.py"):
                self.assertEqual((out / "journal" / name).read_bytes(),
                                 (root / "research/portable-journal" / name).read_bytes())
            for name in ("adapter.py", "server.py", "stage_bridge.py", "compact_trace.py", "otlp_export.py"):
                self.assertEqual((out / "journal" / name).read_bytes(), (root / "gateway" / name).read_bytes())

    def test_bundled_catalog_is_exact_revision_and_matches_staged_routes(self):
        from runtime_layerbase import load_bundled_catalog

        from theseus_repo_search.accepted_catalog import load_accepted_catalog
        from theseus_repo_search.errors import RepoSearchError

        root = Path(__file__).resolve().parents[2]
        revision = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "canary").mkdir()
            routes = out / "canary/gce_catalog_routes.json"
            shutil.copyfile(root / "research/stateless-serving/gce_catalog_routes.json", routes)
            stage_catalog(root, out, revision)
            path = out / "canary/accepted-corpora.json"
            self.assertEqual(path.read_bytes(), subprocess.check_output(
                ["git", "-C", str(root), "show", f"{revision}:producer/accepted-corpora.json"]))
            self.assertEqual(load_bundled_catalog(path), load_accepted_catalog(root / "producer/accepted-corpora.json"))
            document = json.loads(routes.read_text())
            document["routes"].pop()
            routes.write_text(json.dumps(document))
            with self.assertRaises(RepoSearchError):
                stage_catalog(root, out, revision)
            path.unlink()
            with self.assertRaises(RepoSearchError):
                load_bundled_catalog(path)
            path.write_text("{bad")
            with self.assertRaises(RepoSearchError):
                load_bundled_catalog(path)

    def test_staged_host_envelope_preserves_region_and_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            prepared = Path(tmp) / "prepared"
            out = Path(tmp) / "upload"
            for name in ("src", "scripts", "canary", "bundle", "bin"):
                (prepared / "runtime" / name).mkdir(parents=True)
            (prepared / "receipt.json").write_text(json.dumps({
                "status": "PASS", "exact_parity": 6, "restart_parity": True,
            }))
            with (patch("sys.argv", ["stage_preview", "--prepared", str(prepared), "--out", str(out)]),
                  patch("stage_preview.verify_prepared_code", return_value="a" * 40),
                  patch("stage_preview.stage_catalog")):
                main()
            config = json.loads((out / "vercel.json").read_text())
            self.assertEqual(config["functions"]["app.py"], {
                "maxDuration": 60,
                "includeFiles": "{bundle,bin,src,scripts,canary,journal,graphs}/**",
            })
            self.assertEqual(config["regions"], ["fra1"])
