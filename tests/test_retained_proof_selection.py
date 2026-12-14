"""Bounded read-only selection from independently retained observed-run evidence."""
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from theseus_repo_search import cli
from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.retained_proof_selection import select_retained_proofs

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "producer/accepted-corpora.json"
SOURCE = "nikolaou-proof-space"
ARTIFACT = "15f44f717861a3e22e1dba781f3285ec5f7e90f210ab0f79f4f7656d024cae5b"
REVISION = "c8c2fcf8df475c804a4940b0325832962e6f2737"


class RetainedProofSelectionTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_accepted_catalog(CATALOG)

    def test_exact_pins_and_missing_observation(self):
        result = select_retained_proofs(self.catalog,SOURCE,ARTIFACT,REVISION,
                                        ["lean:PD.Gauss.I","lean:PD.Gauss.I'","lean:PD.Gauss.Claim"])
        self.assertEqual(result["counts"],{"INCLUDE":2,"EXCLUDE":0,"UNKNOWN":1})
        self.assertEqual(result["status"],"PARTIAL")
        self.assertEqual([x["declaration"] for x in result["decisions"]],
                         ["lean:PD.Gauss.I","lean:PD.Gauss.I'","lean:PD.Gauss.Claim"])
        self.assertEqual(result["decisions"][2]["reason"],"MISSING_OBSERVATION")

    def test_wrong_artifact_or_revision_never_includes(self):
        for artifact,revision in ((ARTIFACT,"f"*40),("f"*64,REVISION)):
            result = select_retained_proofs(self.catalog,SOURCE,artifact,revision,["lean:PD.Gauss.I"])
            self.assertEqual(result["counts"],{"INCLUDE":0,"EXCLUDE":0,"UNKNOWN":1})
        changed = replace(self.catalog,release_repository="other/repo")
        self.assertEqual(select_retained_proofs(changed,SOURCE,ARTIFACT,REVISION,
                                                ["lean:PD.Gauss.I"])["status"],"UNKNOWN")

    def test_bad_witness_never_includes(self):
        with patch("theseus_repo_search.retained_proof_selection._read_witness",return_value=b"not witness"):
            result = select_retained_proofs(self.catalog,SOURCE,ARTIFACT,REVISION,["lean:PD.Gauss.I"])
        self.assertEqual(result["status"],"DEGRADED")
        self.assertEqual(result["counts"]["INCLUDE"],0)

    def test_bounds_and_cli_no_backend(self):
        for candidates in ([],["lean:PD.Gauss.I"]*2,["lean:T"+str(i) for i in range(33)]):
            with self.assertRaises(ValueError):
                select_retained_proofs(self.catalog,SOURCE,ARTIFACT,REVISION,candidates)
        with patch.object(cli,"_workbench_postgres_reader") as pg, patch.object(cli,"_turso_client") as turso, patch.object(cli,"_emit") as emit:
            rc = cli.main(["query","--catalog",str(CATALOG),"select-proofs",SOURCE,
                           "--artifact",ARTIFACT,"--revision",REVISION,"--candidate","lean:PD.Gauss.I"])
        self.assertEqual(rc,0)
        self.assertEqual(emit.call_args.args[0]["counts"]["INCLUDE"],1)
        pg.assert_not_called()
        turso.assert_not_called()

    def test_complete_nikolaou_and_marton_observations(self):
        result = select_retained_proofs(self.catalog,SOURCE,ARTIFACT,REVISION,
                                        ["lean:PD.Primes.E","lean:PD.Sqrt2.P"])
        self.assertEqual(result["counts"],{"INCLUDE":2,"EXCLUDE":0,"UNKNOWN":0})
        self.assertTrue(all(r["run_id"]=="49368251055" for r in result["decisions"]))
        result = select_retained_proofs(self.catalog,"annals-challenge-marton",
            "1d0d8ce2fbeb279fc9024856a94f788a2ed015dca5aeaee94786040b89d8f17c",
            "e32eb1411db0d700ca874dd695aea92f78699db8",
            ["lean:ConjectureOfMarton.theorem_1_2","lean:ConjectureOfMarton.F"])
        self.assertEqual(result["counts"],{"INCLUDE":0,"EXCLUDE":1,"UNKNOWN":1})
        self.assertEqual(result["decisions"][0]["reason"],"ADMITTED_DEPENDENCY")
