"""Replay retained observed-run evidence, not a new Lean execution."""
from __future__ import annotations

import hashlib
import json
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path

from theseus_repo_search.lean_axioms_output import extract_exact_axiom_reports
from theseus_repo_search.proof_evidence_sidecar import _axioms_from_exact_report
from theseus_repo_search.research_evidence import (
    AuditObservation,
    DeclarationPin,
    Policy,
    Profile,
    ProofSystem,
    select_declarations,
)

E = Path(__file__).resolve().parents[1] / "qa/evidence/gauss-accepted-variants-v0"
NAMES = tuple("PD.Gauss."+name for name in ("I","I'","Iplus","Ialpha","Gp","H","B","Aux.step"))
BASELINE = ("propext","Classical.choice","Quot.sound")


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class GaussEvidenceSnapshotTests(unittest.TestCase):
    def test_exact_observed_run_and_selection_replay(self):
        replay = json.loads((E/"replay.json").read_text())
        archive = E/"gauss-axiom-witness.zip"
        self.assertEqual(digest(archive.read_bytes()),
                         "dec7268abc3304ec08997056b58290ab77d6c8b9ad7eef52dd8a599e09a72848")
        self.assertEqual(replay["provider_zip_sha256"],digest(archive.read_bytes()))
        self.assertEqual(replay["artifact_identity"],"15f44f717861a3e22e1dba781f3285ec5f7e90f210ab0f79f4f7656d024cae5b")
        self.assertEqual(replay["source_revision"],"c8c2fcf8df475c804a4940b0325832962e6f2737")
        with zipfile.ZipFile(archive) as z:
            self.assertEqual(z.read("stderr.txt"),b"")
            self.assertEqual(z.read("exit-code.txt"),b"0\n")
            self.assertEqual(z.read("source-commit.txt").decode().strip(),replay["source_revision"])
            self.assertEqual(z.read("run.txt").decode().splitlines()[:3],
                             ["49ca7598f77b8016e880f6c97b342792c943abe2","49338308021","1"])
            self.assertEqual({name:digest(z.read(name)) for name in replay["environment_members"]},
                             replay["environment_members"])
            raw = z.read("stdout.txt")
        env = digest(json.dumps(replay["environment_members"],sort_keys=True,separators=(",",":")).encode())
        self.assertEqual(env,replay["environment_sha256"])
        reports = extract_exact_axiom_reports(raw,expected_declarations=NAMES,exit_code=0,
                                             expected_stdout_sha256=replay["stdout_sha256"])
        pins = tuple(DeclarationPin(replay["artifact_identity"],replay["source_revision"],name,
                                    ProofSystem.LEAN4,env) for name in NAMES)
        obs = {p:AuditObservation(p,True,True,_axioms_from_exact_report(reports[p.declaration],p.declaration),
                                  replay["provider_zip_sha256"]) for p in pins}
        policy = Policy(ProofSystem.LEAN4,Profile.STRICT,BASELINE)
        selected = select_declarations(pins,{},obs,policy)
        self.assertEqual(selected.counts,{"INCLUDE":8,"EXCLUDE":0,"UNKNOWN":0})
        self.assertEqual(selected.counts,replay["counts"])
        self.assertEqual([{"declaration":d.pin.declaration,"disposition":d.disposition.value,
                           "reason":d.reason,"axioms":list(obs[d.pin].transitive_axioms or ())}
                          for d in selected.decisions],replay["rows"])
        self.assertEqual(select_declarations(pins,{}, {},policy).counts,replay["without_observations"])
        for field in ("artifact_identity","source_revision","environment_sha256"):
            wrong = replace(pins[0],**{field:"f"*64})
            decision = select_declarations((wrong,),{},{wrong:obs[pins[0]]},policy).decisions[0]
            self.assertEqual(decision.reason,"OBSERVATION_PIN_MISMATCH")
            self.assertEqual(decision.disposition.value,"UNKNOWN")
