"""Registry data contracts and real retained witness replay."""
import json
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.retained_proof_selection import (
    _load_registry,
    _parse_registry,
    select_retained_proofs,
)

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "qa/evidence/accepted-axiom-coverage-v0/registry.json"


class ReviewedAuditRegistryTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_accepted_catalog(ROOT/"producer/accepted-corpora.json")
        self.registry = json.loads(REGISTRY.read_text())

    def test_complete_real_inventory_and_provenance(self):
        for panel,source in (("nikolaou","nikolaou-proof-space"),("marton","annals-challenge-marton")):
            receipt = json.loads((REGISTRY.parent/(panel+"-replay.json")).read_text())
            result = select_retained_proofs(self.catalog,source,receipt["artifact_identity"],
                receipt["source_revision"],["lean:"+r["declaration"] for r in receipt["rows"]])
            self.assertEqual(result["counts"],receipt["counts"])
            self.assertEqual([(r["declaration"],r["disposition"],r["reason"],r["axioms"])
                              for r in result["decisions"]],
                             [("lean:"+r["declaration"],r["disposition"],r["reason"],r["axioms"])
                              for r in receipt["rows"]])
            self.assertTrue(all(r["run_id"]=="49368251055" for r in result["decisions"]))

    def test_closed_shape_duplicate_and_overlapping_batches(self):
        cases = []
        bad = json.loads(json.dumps(self.registry))
        bad["audits"][0]["unreviewed"] = True
        cases.append(bad)
        bad = json.loads(json.dumps(self.registry))
        bad["audits"].append(bad["audits"][0])
        cases.append(bad)
        bad = json.loads(json.dumps(self.registry))
        bad["audits"][0]["names"].append(bad["audits"][0]["names"][0])
        cases.append(bad)
        bad = json.loads(json.dumps(self.registry))
        bad["audits"][0]["filename"] = "../other.zip"
        cases.append(bad)
        for value in cases:
            with self.assertRaises((TypeError,ValueError)):
                _parse_registry(json.dumps(value).encode())
        with self.assertRaises(ValueError):
            _parse_registry(b'{"schema":"x","schema":"y","audits":[]}')

    def test_disjoint_batches_allow_independent_runs(self):
        value = json.loads(json.dumps(self.registry))
        item = next(a for a in value["audits"] if len(a["names"])>1)
        total = sum(len(a["names"]) for a in value["audits"])
        other = dict(item,names=item["names"][1:],run=["b"*40,"123","2"])
        item["names"] = item["names"][:1]
        value["audits"].append(other)
        parsed = _parse_registry(json.dumps(value).encode())
        self.assertEqual(parsed[-1].run,("b"*40,"123","2"))
        self.assertEqual(sum(len(a.names) for a in parsed),total)

    def test_corrupt_registry_or_environment_never_admits(self):
        a = next(a for a in _load_registry() if a.source=="nikolaou-proof-space" and len(a.names)>1)
        args = (self.catalog,a.source,a.artifact,a.revision,["lean:"+a.names[0]])
        with patch("theseus_repo_search.retained_proof_selection._load_registry",side_effect=ValueError("invalid")):
            result = select_retained_proofs(*args)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertEqual(result["counts"]["INCLUDE"],0)
        value = json.loads(json.dumps(self.registry))
        next(x for x in value["audits"] if x["witness"]==a.witness)["environment"] = "0"*64
        altered = _parse_registry(json.dumps(value).encode())
        with patch("theseus_repo_search.retained_proof_selection._load_registry",return_value=altered):
            result = select_retained_proofs(*args)
        self.assertEqual(result["status"],"DEGRADED")
        self.assertEqual(result["counts"]["INCLUDE"],0)

    def test_all_batches_are_bound_to_actual_archive_and_catalog(self):
        from theseus_repo_search.retained_proof_selection import _reports

        accepted = {c.source_id:c for c in self.catalog.corpora}
        for audit in _load_registry():
            item = accepted[audit.source]
            self.assertEqual(item.artifact_identity,audit.artifact)
            self.assertEqual(item.fingerprint_sha256,audit.fingerprint)
            self.assertEqual(set(_reports(audit)),set(audit.names))
            for start in range(0,len(audit.names),32):
                result = select_retained_proofs(self.catalog,audit.source,audit.artifact,audit.revision,
                    ["lean:"+n for n in audit.names[start:start+32]])
                self.assertEqual(result["status"],"FOUND")
                self.assertEqual(result["counts"]["UNKNOWN"],0)
                self.assertTrue(all(r["run_id"]==audit.run[1] and r["witness_sha256"]==audit.witness
                                    for r in result["decisions"]))


    def test_disjoint_failed_batch_does_not_hide_healthy_observation(self):
        from dataclasses import replace

        from theseus_repo_search.retained_proof_selection import _reports

        a = next(a for a in _load_registry() if a.source=="nikolaou-proof-space" and len(a.names)>1)
        healthy_name, failed_name = a.names[:2]
        reports = _reports(a)
        healthy = replace(a,names=(healthy_name,))
        failed = replace(a,names=(failed_name,),run=("b"*40,"123","2"))
        for failure in (ValueError("invalid batch"), RuntimeError("archive read"), NotImplementedError("compression"), zlib.error("decode failed"), OverflowError("invalid archive offset")):
            with patch("theseus_repo_search.retained_proof_selection._load_registry",
                       return_value=(healthy,failed)), patch(
                       "theseus_repo_search.retained_proof_selection._reports",
                       side_effect=[{healthy_name:reports[healthy_name]},failure]):
                result = select_retained_proofs(self.catalog,a.source,a.artifact,a.revision,
                                                ["lean:"+failed_name,"lean:"+healthy_name])
            self.assertEqual(result["status"],"DEGRADED")
            self.assertEqual(result["counts"],{"INCLUDE":1,"EXCLUDE":0,"UNKNOWN":1})
            self.assertEqual([r["disposition"] for r in result["decisions"]],["UNKNOWN","INCLUDE"])

    def test_decoder_failure_is_degraded(self):
        a = _load_registry()[0]
        with patch("theseus_repo_search.retained_proof_selection._load_registry",
                   side_effect=RecursionError("decoder depth")):
            result = select_retained_proofs(self.catalog,a.source,a.artifact,a.revision,
                                            ["lean:"+a.names[0]])
        self.assertEqual(result["status"],"DEGRADED")
        self.assertEqual(result["counts"]["INCLUDE"],0)

    def test_reads_real_witness_without_unbounded_archive_read(self):
        import zipfile

        from theseus_repo_search.retained_proof_selection import _reports

        for audit in _load_registry():
            with patch.object(zipfile.ZipFile,"read",side_effect=AssertionError("unbounded archive read")):
                reports = _reports(audit)
            self.assertEqual(set(reports),set(audit.names))
