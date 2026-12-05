"""Verify pinned qualification evidence, without granting release authority.

The caller supplies independently obtained run identity and qualification digest.
This local comparison is not a substitute for verifying the hosted run.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import TYPE_CHECKING

from theseus_repo_search.artifact import load_artifact
from theseus_repo_search.json_contract import require_fields, strict_json_loads
from theseus_repo_search.model import ArtifactManifest
from theseus_repo_search.replay_contract import validate_registered_replay_provenance

if TYPE_CHECKING:
    from scripts.compare_lexical_refresh import compare
elif __package__:
    from .compare_lexical_refresh import compare
else:
    from compare_lexical_refresh import compare

WORKFLOW_REF = "TeaShaman-cyber/theseus-repo-search-lab/.github/workflows/lentil-lexical-refresh-pilot.yml@refs/heads/main"
EXPANSION_WORKFLOW_REF = "TeaShaman-cyber/theseus-repo-search-lab/.github/workflows/lexical-refresh-expansion.yml@refs/heads/main"
MEMBERS = ("consumer-receipt", "parity", "coverage", "replay")
QUALIFICATION_FIELDS = {
    "schema", "status", "baseline_identity", "candidate_identity",
    "repository_head", "source_free_replay", "release_authority",
} | {name.replace("-", "_") + "_sha256" for name in MEMBERS}


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _object(data: bytes, label: str) -> dict[str, object]:
    value = strict_json_loads(data.decode("utf-8"))
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be an object")
    return value


def verify(
    baseline: Path, candidate: Path, evidence: Path, *,
    baseline_identity: str, candidate_identity: str, repository_head: str,
    run_id: str, run_attempt: str, qualification_sha256: str,
    expected_workflow_ref: str = WORKFLOW_REF,
) -> dict[str, object]:
    if expected_workflow_ref not in (WORKFLOW_REF, EXPANSION_WORKFLOW_REF):
        raise ValueError("unregistered qualification workflow")
    if not re.fullmatch(r"[0-9a-f]{40}", repository_head):
        raise ValueError("invalid repository head")
    if not all(re.fullmatch(r"[0-9a-f]{64}", value) for value in
               (baseline_identity, candidate_identity, qualification_sha256)):
        raise ValueError("invalid identity or digest pin")
    if not all(re.fullmatch(r"[1-9][0-9]*", value) for value in (run_id, run_attempt)):
        raise ValueError("invalid run identity")
    qualification_bytes = (evidence / "qualification.json").read_bytes()
    if _digest(qualification_bytes) != qualification_sha256:
        raise ValueError("qualification digest mismatch")
    qualification = require_fields(
        _object(qualification_bytes, "qualification"), "qualification", QUALIFICATION_FIELDS,
    )
    expected = {
        "schema": "theseus.lexical-refresh-qualification.v2", "status": "PASS",
        "baseline_identity": baseline_identity, "candidate_identity": candidate_identity,
        "repository_head": repository_head, "source_free_replay": True,
        "release_authority": "NONE",
    }
    if any(qualification[k] != v for k, v in expected.items()) or qualification["source_free_replay"] is not True:
        raise ValueError("qualification binding mismatch")
    members = {}
    for name in MEMBERS:
        body = (evidence / f"{name}.json").read_bytes()
        if _digest(body) != qualification[name.replace("-", "_") + "_sha256"]:
            raise ValueError(f"{name} digest mismatch")
        members[name] = _object(body, name)
    parity = compare(baseline, candidate, baseline_identity)
    if parity["status"] != "PASS" or parity["candidate_identity"] != candidate_identity or parity != members["parity"]:
        raise ValueError("qualification parity mismatch")
    for name in ("coverage", "replay"):
        if (members[name].get("status"), members[name].get("artifact_identity")) != ("PASS", candidate_identity):
            raise ValueError(f"{name} binding mismatch")
    manifest = load_artifact(candidate)[0]
    if not isinstance(manifest, ArtifactManifest):
        raise TypeError("qualification requires Git artifact")
    validate_registered_replay_provenance(candidate, manifest, members["replay"].get("provenance"))
    consumer = members["consumer-receipt"]
    if (consumer.get("schema"), consumer.get("result")) != ("theseus.repo-search-consumer-receipt.v2", "PASS"):
        raise ValueError("consumer receipt status mismatch")
    if consumer.get("workflow") != {
        "repository_head": repository_head, "workflow_sha": repository_head,
        "workflow_ref": expected_workflow_ref, "run_id": run_id, "run_attempt": run_attempt,
    }:
        raise ValueError("consumer workflow binding mismatch")
    artifact = require_fields(consumer.get("artifact"), "consumer artifact",
                              {"name", "identity", "source_repo", "source_commit", "source_subdir"})
    if (artifact["identity"], artifact["source_repo"], artifact["source_commit"], artifact["source_subdir"]) != (
        candidate_identity, manifest.source_repo, manifest.source_commit, manifest.source_subdir,
    ):
        raise ValueError("consumer artifact binding mismatch")
    projection = require_fields(consumer.get("projection"), "consumer projection",
                                {"quick_check", "artifact_identity", "db_sha256"})
    db_digest = projection["db_sha256"]
    if ((projection["quick_check"], projection["artifact_identity"]) != ("ok", candidate_identity)
            or not isinstance(db_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", db_digest)):
        raise ValueError("consumer projection binding mismatch")
    if consumer.get("replay") != {
        "status": "PASS", "artifact_identity": candidate_identity,
        "sha256": qualification["replay_sha256"],
    }:
        raise ValueError("consumer replay binding mismatch")
    return {"status": "PASS", "candidate_identity": candidate_identity,
            "baseline_identity": baseline_identity, "qualification_sha256": qualification_sha256,
            "repository_head": repository_head, "run_id": run_id, "run_attempt": run_attempt,
            "release_authority": "NONE"}
