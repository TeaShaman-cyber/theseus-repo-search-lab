"""Narrow reviewed historical witness resolver; not a new execution or live certification.

Only explicitly reviewed, source-bound provider artifacts can yield INCLUDE.
No arbitrary user-supplied receipt or producer metadata becomes an observation.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
import zlib
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from .accepted_catalog import AcceptedCatalog, accepted_catalog_sha256
from .json_contract import require_fields, require_string, strict_json_loads
from .lean_axioms_output import MAX_STDOUT_BYTES, extract_exact_axiom_reports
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
    run: tuple[str, str, str]


_BASELINE = ("propext","Classical.choice","Quot.sound")
_ROOT = Path(__file__).resolve().parents[2] / "qa/evidence/accepted-axiom-coverage-v0"
_MAX_REGISTRY_BYTES = 4 * 1024 * 1024
_MAX_BATCHES = 256
_MAX_NAMES = 512
_MAX_ZIP_BYTES = 65536
_ENVIRONMENT_MEMBERS = (
    "lean-version.txt", "lean-binary.sha256", "source.sha256",
    "source-commit.txt", "compiled-module.sha256",
    "resolved-lake-manifest.json", "run.txt",
)
_ARCHIVE_MEMBERS = frozenset((*_ENVIRONMENT_MEMBERS,"stdout.txt","stderr.txt","exit-code.txt"))


def _digest_text(value: object, size: int) -> str:
    text = require_string(value,"digest")
    if re.fullmatch(r"[a-f0-9]{"+str(size)+r"}",text) is None:
        raise ValueError("invalid digest")
    return text


def _parse_registry(raw: bytes) -> tuple[_ReviewedAudit, ...]:
    if not raw or len(raw)>_MAX_REGISTRY_BYTES:
        raise ValueError("invalid reviewed registry size")
    root = require_fields(strict_json_loads(raw.decode("utf-8")),"registry",{"schema","audits"})
    batches = root["audits"]
    if root["schema"]!="theseus.reviewed-audit-registry.v1" or not isinstance(batches,list) or len(batches)>_MAX_BATCHES:
        raise ValueError("invalid reviewed registry schema or batch count")
    result: list[_ReviewedAudit] = []
    seen: set[tuple[str,str,str,str]] = set()
    for entry in batches:
        item = require_fields(entry,"audit",{"source","artifact","revision","fingerprint","environment","witness","stdout","filename","lock","names","run"})
        source = require_string(item["source"],"source")
        filename = require_string(item["filename"],"filename")
        if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,127}",source) is None or re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,127}\.zip",filename) is None:
            raise ValueError("invalid reviewed source or witness filename")
        names = item["names"]
        run = item["run"]
        if not isinstance(names,list) or not 1<=len(names)<=_MAX_NAMES or any(
            not isinstance(n,str) or not 1<=len(n)<=507 or any(ch in n for ch in "\r\n\x00") for n in names
        ):
            raise ValueError("invalid reviewed declaration inventory")
        if not isinstance(run,list) or len(run)!=3:
            raise ValueError("invalid reviewed run identity")
        head = _digest_text(run[0],40)
        run_id = require_string(run[1],"run id")
        attempt = require_string(run[2],"run attempt")
        if re.fullmatch(r"[1-9][0-9]{0,19}",run_id) is None or re.fullmatch(r"[1-9][0-9]{0,5}",attempt) is None:
            raise ValueError("invalid reviewed run number")
        audit = _ReviewedAudit(
            source=source,artifact=_digest_text(item["artifact"],64),
            revision=_digest_text(item["revision"],40),fingerprint=_digest_text(item["fingerprint"],64),
            environment=_digest_text(item["environment"],64),witness=_digest_text(item["witness"],64),
            stdout=_digest_text(item["stdout"],64),filename=filename,lock=_digest_text(item["lock"],64),
            names=tuple(names),run=(head,run_id,attempt),
        )
        for name in audit.names:
            key = (audit.source,audit.artifact,audit.revision,name)
            if key in seen:
                raise ValueError("overlapping reviewed declaration batches")
            seen.add(key)
        result.append(audit)
    return tuple(result)


def _load_registry() -> tuple[_ReviewedAudit, ...]:
    with (_ROOT/"registry.json").open("rb") as stream:
        return _parse_registry(stream.read(_MAX_REGISTRY_BYTES+1))


def _read_witness(audit: _ReviewedAudit) -> bytes:
    # Only a reviewed registry basename, never a request-supplied path.
    path = _ROOT / audit.filename
    if path.resolve().parent!=_ROOT.resolve():
        raise ValueError("reviewed witness outside evidence directory")
    with path.open("rb") as stream:
        return stream.read(_MAX_ZIP_BYTES+1)


def _read_member(archive: zipfile.ZipFile, member: zipfile.ZipInfo) -> bytes:
    """Bound each read as well as the declared and accumulated size."""
    data = bytearray()
    with archive.open(member) as stream:
        while chunk := stream.read(65536):
            data.extend(chunk)
            if len(data)>MAX_STDOUT_BYTES or len(data)>member.file_size:
                raise ValueError("reviewed witness member exceeds bounds")
    if len(data)!=member.file_size:
        raise ValueError("reviewed witness member length mismatch")
    return bytes(data)


def _reports(audit: _ReviewedAudit) -> dict[str, bytes]:
    raw = _read_witness(audit)
    if len(raw)>_MAX_ZIP_BYTES or sha256(raw).hexdigest()!=audit.witness:
        raise ValueError("reviewed witness digest mismatch")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        if (len(members)!=len(_ARCHIVE_MEMBERS) or {m.filename for m in members}!=_ARCHIVE_MEMBERS
                or any(m.file_size>MAX_STDOUT_BYTES or m.flag_bits & 1
                       or m.compress_type not in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED) for m in members)
                or sum(m.file_size for m in members)>2*MAX_STDOUT_BYTES):
            raise ValueError("invalid reviewed witness inventory")
        contents = {member.filename:_read_member(archive,member) for member in members}
        if (contents["stderr.txt"] or contents["exit-code.txt"]!=b"0\n"
                or contents["source-commit.txt"].decode().strip()!=audit.revision
                or tuple(contents["run.txt"].decode().splitlines()[:3])!=audit.run
                or sha256(contents["resolved-lake-manifest.json"]).hexdigest()!=audit.lock):
            raise ValueError("reviewed witness execution mismatch")
        env = {name:sha256(contents[name]).hexdigest() for name in _ENVIRONMENT_MEMBERS}
        if sha256(json.dumps(env,sort_keys=True,separators=(",",":")).encode()).hexdigest()!=audit.environment:
            raise ValueError("reviewed witness environment mismatch")
        return extract_exact_axiom_reports(contents["stdout.txt"],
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
    rows: list[dict[str, object]]
    degraded = False
    if item is None or item.artifact_identity!=artifact:
        rows = [_unknown(c,"ACCEPTED_ARTIFACT_MISMATCH") for c in candidates]
    elif catalog.release_repository!="TeaShaman-cyber/theseus-repo-search-lab":
        rows = [_unknown(c,"MISSING_MATCHING_REVIEWED_OBSERVATION") for c in candidates]
    else:
        try:
            audits = _load_registry()
        except (OSError,ValueError,TypeError,RecursionError):
            degraded = True
            rows = [_unknown(c,"REVIEWED_REGISTRY_UNAVAILABLE") for c in candidates]
        else:
            matching = tuple(a for a in audits if
                (a.source,a.artifact,a.revision,a.fingerprint)==(source_id,artifact,revision,item.fingerprint_sha256))
            by_candidate: dict[str,dict[str,object]] = {
                c:_unknown(c,"MISSING_OBSERVATION" if matching else "MISSING_MATCHING_REVIEWED_OBSERVATION")
                for c in candidates}
            for audit in matching:
                requested = [c for c in candidates if c[5:] in audit.names]
                if not requested:
                    continue
                try:
                    reports = _reports(audit)
                except (OSError,ValueError,KeyError,RuntimeError,OverflowError,zipfile.BadZipFile,zlib.error):
                    degraded = True
                    for c in requested:
                        by_candidate[c] = _unknown(c,"RETAINED_WITNESS_UNAVAILABLE")
                    continue
                pins = tuple(DeclarationPin(artifact,revision,c[5:],ProofSystem.LEAN4,audit.environment)
                             for c in requested)
                observations = {p:AuditObservation(p,True,True,
                                  _axioms_from_exact_report(reports[p.declaration],p.declaration),audit.witness)
                                for p in pins}
                selection = select_declarations(pins,{},observations,Policy(ProofSystem.LEAN4,Profile.STRICT,_BASELINE))
                for d in selection.decisions:
                    row: dict[str, Any] = {"declaration":"lean:"+d.pin.declaration,
                                           "disposition":d.disposition.value,"reason":d.reason}
                    if d.observation is not None:
                        row.update(axioms=list(d.observation.transitive_axioms or ()),
                                   environment_sha256=audit.environment,witness_sha256=audit.witness,
                                   run_id=audit.run[1],run_attempt=int(audit.run[2]))
                    by_candidate["lean:"+d.pin.declaration] = row
            rows = [by_candidate[c] for c in candidates]
    counts = {state:sum(r["disposition"]==state for r in rows) for state in ("INCLUDE","EXCLUDE","UNKNOWN")}
    status = ("DEGRADED" if degraded else "UNKNOWN" if counts["UNKNOWN"]==len(rows)
              else "PARTIAL" if counts["UNKNOWN"] else "FOUND")
    return {"schema":"theseus.repo-search.retained-proof-selection.v1","status":status,
            "source_id":source_id,"artifact_identity":artifact,"source_revision":revision,
            "catalog_sha256":accepted_catalog_sha256(catalog),"profile":"STRICT",
            "baseline_axioms":list(_BASELINE),"counts":counts,"decisions":rows,
            "boundary":"Historical reviewed audit in its observed environment; no new execution, statement fidelity or live proof certification. Unregistered declarations remain UNKNOWN."}
