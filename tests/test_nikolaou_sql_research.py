"""Bounded controls for the released mixed-dependency SQL replay."""
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[1] / "research/nikolaou-export/replay.py"
SPEC = importlib.util.spec_from_file_location("nikolaou_sql_replay", PATH)
REPLAY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REPLAY)


def fixture():
    return {
        "nodes": [{"name": "a", "deps": [1, 1]}, {"name": "B.a", "deps": [0]},
                  {"name": "c", "deps": []}],
        "proofs": [
            {"const": "PD.P", "consts": [{"name": "a"}], "closure": [0, 1], "closure_size": 2},
            {"const": "PD.Q", "consts": [{"name": "c"}], "closure": [2], "closure_size": 1},
        ],
    }


class NikolaouSQLResearchTests(unittest.TestCase):
    def test_flatten_preserves_exact_names_and_raw_edge_occurrences(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(REPLAY.flatten(fixture(), root), [{0, 1}, {2}])
            self.assertEqual((root / "edges.csv").read_text().splitlines(),
                             ["dependent,dependency", "0,1", "0,1", "1,0"])

    def test_rejects_bad_indices_and_duplicate_names(self):
        for fault in ("index", "name", "closure"):
            data = fixture()
            if fault == "index":
                data["nodes"][0]["deps"] = [-1]
            elif fault == "name":
                data["nodes"][1]["name"] = "a"
            else:
                data["proofs"][0]["closure"] = [0, 0]
            with (
                self.subTest(fault=fault),
                tempfile.TemporaryDirectory() as tmp,
                self.assertRaises(ValueError),
            ):
                REPLAY.flatten(data, Path(tmp))

    @unittest.skipUnless(shutil.which("duckdb"), "native DuckDB CLI required")
    def test_recursive_sql_deduplicates_cycles_and_preserves_edge_counts(self):
        r = REPLAY.replay(fixture())
        self.assertEqual((r["edge_entries"], r["distinct_edges"]), (3, 2))
        self.assertEqual((r["closure_entries"], r["proofs"], r["pair_counts_verified"]), (3, 2, 1))
        self.assertEqual((r["missing"], r["extra"]), (0, 0))

    @unittest.skipUnless(shutil.which("duckdb"), "native DuckDB CLI required")
    def test_same_size_wrong_closure_fails(self):
        data = fixture()
        data["proofs"][0]["closure"] = [0, 2]
        with self.assertRaisesRegex(ValueError, "closure or pair-count mismatch"):
            REPLAY.replay(data)

    def test_sql_script_is_stdin_not_a_process_argument(self):
        row = {"edge_entries": 3, "distinct_edges": 2, "closure_entries": 3, "proofs": 2,
               "missing": 0, "extra": 0, "pairs": [{"a": 0, "b": 1, "intersection": 0, "union_size": 3}]}
        with patch.object(REPLAY.subprocess, "run", return_value=subprocess.CompletedProcess(
                [], 0, json.dumps([row]), "")) as run:
            self.assertEqual(REPLAY.replay(fixture())["pair_counts_verified"], 1)
        self.assertEqual(run.call_args.args[0],
                         ["duckdb", "-batch", "-bail", "-no-init", "-json", ":memory:"])
        self.assertEqual(run.call_args.kwargs["input"], REPLAY.SQL.read_text())
        self.assertEqual(run.call_args.kwargs["timeout"], 90)
