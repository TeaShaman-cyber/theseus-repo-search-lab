"""Narrow reviewed historical witness resolver; not a new execution or live certification.

Only explicitly reviewed, source-bound provider artifacts can yield INCLUDE.
No arbitrary user-supplied receipt or producer metadata becomes an observation.
"""
from __future__ import annotations

import io
import re
import zipfile
from hashlib import sha256
from pathlib import Path
from typing import Any

from .accepted_catalog import AcceptedCatalog, accepted_catalog_sha256
from .lean_axioms_output import extract_exact_axiom_reports
from .proof_evidence_sidecar import _axioms_from_exact_report
from .research_evidence import (
    AuditObservation,
    DeclarationPin,
    Policy,
    Profile,
    ProofSystem,
    select_declarations,
)

_SOURCE = "nikolaou-proof-space"
_ARTIFACT = "15f44f717861a3e22e1dba781f3285ec5f7e90f210ab0f79f4f7656d024cae5b"
_REVISION = "c8c2fcf8df475c804a4940b0325832962e6f2737"
_FINGERPRINT = "0806d1ff6020843c66e27b009b17888dbbab261cff9ed05d4a5dbb5bc6e889b5"
_ENVIRONMENT = "08f7f2c1095b4c43c025deb1052e8c89e50d8765a968b7de35be090f5a3715b1"
_WITNESS = "dec7268abc3304ec08997056b58290ab77d6c8b9ad7eef52dd8a599e09a72848"
_STDOUT = "b8ffe07382c4e38d80d4877c4c51c339a3d8938ca53226f2dce448ee16dae4dc"
_NAMES = tuple("PD.Gauss."+n for n in ("I","I'","Iplus","Ialpha","Gp","H","B","Aux.step"))
_BASELINE = ("propext","Classical.choice","Quot.sound")


def _read_gauss_witness() -> bytes:
    path = Path(__file__).resolve().parents[2] / "qa/evidence/gauss-accepted-variants-v0/gauss-axiom-witness.zip"
    with path.open("rb") as stream:
        return stream.read(65537)


def _gauss_reports() -> dict[str, bytes]:
    raw = _read_gauss_witness()
    if len(raw)>65536 or sha256(raw).hexdigest()!=_WITNESS:
        raise ValueError("reviewed witness digest mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if (archive.read("stderr.txt") or archive.read("exit-code.txt")!=b"0\n"
                or archive.read("source-commit.txt").decode().strip()!=_REVISION
                or archive.read("run.txt").decode().splitlines()[:3]!=
                ["49ca7598f77b8016e880f6c97b342792c943abe2","49338308021","1"]):
            raise ValueError("reviewed witness execution mismatch")
        return extract_exact_axiom_reports(archive.read("stdout.txt"),
            expected_declarations=_NAMES,exit_code=0,expected_stdout_sha256=_STDOUT)


def _unknown(candidate: str, reason: str) -> dict[str, object]:
    return {"declaration":candidate,"disposition":"UNKNOWN","reason":reason}


def select_retained_proofs(catalog: AcceptedCatalog, source_id: str, artifact: str,
                           revision: str, candidates: list[str]) -> dict[str, object]:
    """Strict selection in a fixed accepted identity, no retrieval backend calls."""
    if (not 1<=len(candidates)<=32 or len(set(candidates))!=len(candidates)
            or any(not c.startswith("lean:") or not 5<len(c)<=512 or
                   any(ch in c for ch in "\r\n\x00") for c in candidates)
            or re.fullmatch(r"[a-f0-9]{64}",artifact) is None
            or re.fullmatch(r"[a-f0-9]{40}",revision) is None):
        raise ValueError("expected exact pins and 1..32 distinct Lean declaration IDs")
    item = next((c for c in catalog.corpora if c.source_id==source_id),None)
    rows: list[dict[str, object]]
    degraded = False
    if item is None or item.artifact_identity!=artifact:
        rows = [_unknown(c,"ACCEPTED_ARTIFACT_MISMATCH") for c in candidates]
    elif (catalog.release_repository!="TeaShaman-cyber/theseus-repo-search-lab"
          or (source_id,artifact,revision,item.fingerprint_sha256)!=(_SOURCE,_ARTIFACT,_REVISION,_FINGERPRINT)):
        rows = [_unknown(c,"MISSING_MATCHING_REVIEWED_OBSERVATION") for c in candidates]
    else:
        try:
            reports = _gauss_reports()
        except (OSError,ValueError,KeyError,zipfile.BadZipFile):
            degraded = True
            rows = [_unknown(c,"RETAINED_WITNESS_UNAVAILABLE") for c in candidates]
        else:
            pins = tuple(DeclarationPin(artifact,revision,c[5:],ProofSystem.LEAN4,_ENVIRONMENT)
                         for c in candidates)
            observations = {p:AuditObservation(p,True,True,
                              _axioms_from_exact_report(reports[p.declaration],p.declaration),_WITNESS)
                            for p in pins if p.declaration in reports}
            selection = select_declarations(pins,{},observations,Policy(ProofSystem.LEAN4,Profile.STRICT,_BASELINE))
            rows = []
            for d in selection.decisions:
                row: dict[str, Any] = {"declaration":"lean:"+d.pin.declaration,
                                       "disposition":d.disposition.value,"reason":d.reason}
                if d.observation is not None:
                    row.update(axioms=list(d.observation.transitive_axioms or ()),
                               environment_sha256=_ENVIRONMENT,witness_sha256=_WITNESS,
                               run_id="49338308021",run_attempt=1)
                rows.append(row)
    counts = {state:sum(r["disposition"]==state for r in rows) for state in ("INCLUDE","EXCLUDE","UNKNOWN")}
    status = ("DEGRADED" if degraded else "UNKNOWN" if counts["UNKNOWN"]==len(rows)
              else "PARTIAL" if counts["UNKNOWN"] else "FOUND")
    return {"schema":"theseus.repo-search.retained-proof-selection.v1","status":status,
            "source_id":source_id,"artifact_identity":artifact,"source_revision":revision,
            "catalog_sha256":accepted_catalog_sha256(catalog),"profile":"STRICT",
            "baseline_axioms":list(_BASELINE),"counts":counts,"decisions":rows,
            "boundary":"Historical reviewed audit in its observed environment; no new execution, statement fidelity or live proof certification. Unregistered declarations remain UNKNOWN."}
