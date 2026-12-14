"""Narrow reviewed historical witness resolver; not a new execution or live certification.

Only explicitly reviewed, source-bound provider artifacts can yield INCLUDE.
No arbitrary user-supplied receipt or producer metadata becomes an observation.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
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


@dataclass(frozen=True)
class _ReviewedAudit:
    source: str
    artifact: str
    revision: str
    fingerprint: str
    environment: str
    witness: str
    stdout: str
    filename: str
    lock: str
    names: tuple[str, ...]


_BASELINE = ("propext","Classical.choice","Quot.sound")
_RUN = ("2433645dc5357f59c5fd0df1afa27a58262585af","49368251055","1")

_AUDITS = (
    _ReviewedAudit(
        'nikolaou-proof-space',
        '15f44f717861a3e22e1dba781f3285ec5f7e90f210ab0f79f4f7656d024cae5b',
        'c8c2fcf8df475c804a4940b0325832962e6f2737',
        '0806d1ff6020843c66e27b009b17888dbbab261cff9ed05d4a5dbb5bc6e889b5',
        '6f3632a9ebd551433aaf2399a376c730f53b2277311e988cc2a8bf080e8ac155',
        '4944f3a8df7c86ab51524376866ecc72cf4f04ffac576fc19594e4fb84d89519',
        '5cd3086d6e11e85e5aa9153725cf995e35d78b08d114f344af70ad830ad3a61d',
        'nikolaou.zip',
        'd19f48c6b2aeea9d2369c634d1f18dc26119207325569052a48f861ff8790d06',
        (
            'PD.Gauss.Aux.step',
            'PD.Gauss.B',
            'PD.Gauss.Gp',
            'PD.Gauss.H',
            'PD.Gauss.I',
            "PD.Gauss.I'",
            'PD.Gauss.Ialpha',
            'PD.Gauss.Iplus',
            'PD.Primes.Aux.missingPrime',
            'PD.Primes.E',
            "PD.Primes.E'",
            'PD.Primes.Ealpha',
            'PD.Primes.Eplus',
            'PD.Primes.Eu',
            'PD.Primes.F',
            'PD.Primes.Furst.infinite_of_open',
            'PD.Primes.Furst.isClosed_multiples',
            'PD.Primes.Furst.union_multiples',
            'PD.Primes.G',
            'PD.Primes.M',
            'PD.Sqrt2.Aux.descent',
            'PD.Sqrt2.Aux.two_dvd_of_two_dvd_sq',
            "PD.Sqrt2.Aux.two_dvd_of_two_dvd_sq'",
            'PD.Sqrt2.P',
            "PD.Sqrt2.P'",
            'PD.Sqrt2.Palpha',
            'PD.Sqrt2.Pplus',
            'PD.Sqrt2.R',
            'PD.Sqrt2.T',
            'PD.Sqrt2.V',
        ),
    ),
    _ReviewedAudit(
        'annals-challenge-marton',
        '1d0d8ce2fbeb279fc9024856a94f788a2ed015dca5aeaee94786040b89d8f17c',
        'e32eb1411db0d700ca874dd695aea92f78699db8',
        '034c0ab9a11e5e03145372158a78fd388494a84da46df4d18b3a7dd8bacfc03b',
        '8b7bdc60f5ec102efdb067fa3e51dd14b72b2977bc396b57dbebca6ddda7d9ac',
        '4a38e9f24b6f41e00cf7b33bceb6cabeea3cfe48836f63cd42fc17cb20970e72',
        '9825a128f34059fda29884850fbca3a07371d2f5faee698da4a5d843580d403d',
        'marton.zip',
        'b25d285ccf3d7d0c12fff8f0037db3a50419e25f05d115858ee1bd282a6eb08b',
        (
            'ConjectureOfMarton.theorem_1_2',
        ),
    ),
)


def _read_witness(audit: _ReviewedAudit) -> bytes:
    path = Path(__file__).resolve().parents[2] / "qa/evidence/accepted-axiom-coverage-v0" / audit.filename
    with path.open("rb") as stream:
        return stream.read(65537)


def _reports(audit: _ReviewedAudit) -> dict[str, bytes]:
    raw = _read_witness(audit)
    if len(raw)>65536 or sha256(raw).hexdigest()!=audit.witness:
        raise ValueError("reviewed witness digest mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if (archive.read("stderr.txt") or archive.read("exit-code.txt")!=b"0\n"
                or archive.read("source-commit.txt").decode().strip()!=audit.revision
                or tuple(archive.read("run.txt").decode().splitlines()[:3])!=_RUN
                or sha256(archive.read("resolved-lake-manifest.json")).hexdigest()!=audit.lock):
            raise ValueError("reviewed witness execution mismatch")
        return extract_exact_axiom_reports(archive.read("stdout.txt"),
            expected_declarations=audit.names,exit_code=0,expected_stdout_sha256=audit.stdout)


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
    audit = next((a for a in _AUDITS if (a.source,a.artifact,a.revision)==(source_id,artifact,revision)),None)
    rows: list[dict[str, object]]
    degraded = False
    if item is None or item.artifact_identity!=artifact:
        rows = [_unknown(c,"ACCEPTED_ARTIFACT_MISMATCH") for c in candidates]
    elif (catalog.release_repository!="TeaShaman-cyber/theseus-repo-search-lab"
          or audit is None or item.fingerprint_sha256!=audit.fingerprint):
        rows = [_unknown(c,"MISSING_MATCHING_REVIEWED_OBSERVATION") for c in candidates]
    else:
        try:
            reports = _reports(audit)
        except (OSError,ValueError,KeyError,zipfile.BadZipFile):
            degraded = True
            rows = [_unknown(c,"RETAINED_WITNESS_UNAVAILABLE") for c in candidates]
        else:
            pins = tuple(DeclarationPin(artifact,revision,c[5:],ProofSystem.LEAN4,audit.environment)
                         for c in candidates)
            observations = {p:AuditObservation(p,True,True,
                              _axioms_from_exact_report(reports[p.declaration],p.declaration),audit.witness)
                            for p in pins if p.declaration in reports}
            selection = select_declarations(pins,{},observations,Policy(ProofSystem.LEAN4,Profile.STRICT,_BASELINE))
            rows = []
            for d in selection.decisions:
                row: dict[str, Any] = {"declaration":"lean:"+d.pin.declaration,
                                       "disposition":d.disposition.value,"reason":d.reason}
                if d.observation is not None:
                    row.update(axioms=list(d.observation.transitive_axioms or ()),
                               environment_sha256=audit.environment,witness_sha256=audit.witness,
                               run_id=_RUN[1],run_attempt=1)
                rows.append(row)
    counts = {state:sum(r["disposition"]==state for r in rows) for state in ("INCLUDE","EXCLUDE","UNKNOWN")}
    status = ("DEGRADED" if degraded else "UNKNOWN" if counts["UNKNOWN"]==len(rows)
              else "PARTIAL" if counts["UNKNOWN"] else "FOUND")
    return {"schema":"theseus.repo-search.retained-proof-selection.v1","status":status,
            "source_id":source_id,"artifact_identity":artifact,"source_revision":revision,
            "catalog_sha256":accepted_catalog_sha256(catalog),"profile":"STRICT",
            "baseline_axioms":list(_BASELINE),"counts":counts,"decisions":rows,
            "boundary":"Historical reviewed audit in its observed environment; no new execution, statement fidelity or live proof certification. Unregistered declarations remain UNKNOWN."}
