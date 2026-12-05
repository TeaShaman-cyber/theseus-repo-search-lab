#!/usr/bin/env python3
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from theseus_repo_search.accepted_catalog import parse_accepted_catalog
from theseus_repo_search.artifact import (
    artifact_identity,
    canonical_artifact_member_names,
    load_artifact,
)
from theseus_repo_search.evidence_class import release_replay_evidence
from theseus_repo_search.json_contract import require_fields, strict_json_loads
from theseus_repo_search.model import ArtifactManifest, ArtifactManifestV2
from theseus_repo_search.producer_config import LeanArchiveSource, LeanGitSource
from theseus_repo_search.replay_contract import (
    static_producer_pin,
    validate_registered_replay_manifest,
    validate_registered_replay_provenance,
)

if TYPE_CHECKING:
    from scripts.git_source_reference import (
        SOURCE_REFERENCE_FORMAT,
        validate_git_reference,
    )
    from scripts.native_checkpoint_recovery import validate_recovery_pins
elif __package__:
    from .git_source_reference import SOURCE_REFERENCE_FORMAT, validate_git_reference
    from .native_checkpoint_recovery import validate_recovery_pins
else:
    from git_source_reference import SOURCE_REFERENCE_FORMAT, validate_git_reference
    from native_checkpoint_recovery import validate_recovery_pins

RECEIPT_SCHEMA = "theseus.repo-search-accepted-artifact-release-receipt.v1"
FINGERPRINT_SCHEMA = "theseus.repo-search-accepted-artifact-fingerprint.v1"
CHECKPOINT_WORKFLOW = ".github/workflows/lean-native-checkpoint-consumer.yml"
CHECKPOINT_REF = f"TeaShaman-cyber/theseus-repo-search-lab/{CHECKPOINT_WORKFLOW}@refs/heads/main"
LEXICAL_REFRESH_WORKFLOW = ".github/workflows/lentil-lexical-refresh-pilot.yml"
LEXICAL_REFRESH_REF = f"TeaShaman-cyber/theseus-repo-search-lab/{LEXICAL_REFRESH_WORKFLOW}@refs/heads/main"
LEXICAL_EXPANSION_WORKFLOW = ".github/workflows/lexical-refresh-expansion.yml"


@dataclass(frozen=True)
class LexicalRefreshProfile:
    source_id: str
    runner: str
    workflow: str
    run_head: str
    archive_sha256: str
    receipt_sha256: str
    candidate_identity: str
    qualification_sha256: str

    @property
    def workflow_ref(self) -> str:
        return f"TeaShaman-cyber/theseus-repo-search-lab/{self.workflow}@refs/heads/main"

    @property
    def evidence(self) -> Path:
        return Path(f"producer/pilots/{self.source_id}-lexical-refresh-evidence")


# Deliberately finite: only independently qualified, reviewed generations.
_LEXICAL_PROFILES = {
    "producer/sources/lentil.json": LexicalRefreshProfile(
        "lentil", "producer/runners/leandepviz-exact-names.json", LEXICAL_REFRESH_WORKFLOW,
        "535831ac96866eaa6fb62a0f52a3c00bf5841a33",
        "3022cc046dbab8af41651a42caaf7dbe649d8a2171196b1fa933de7c9fdb6027",
        "db127d784da217d4329f558df6c11d7e491644528cf1dcbd8e4ee9d39b9d5045",
        "547fcfcff3a8808ea6ec93a5383e74abc8a27dcf3fc6ca9d51bd6f375bcbdefa",
        "ef511631646e483ca49e08b1f77e3a1903e42e2b0cbf3f02833fa0174b31b730",
    ),
    "producer/sources/veil.json": LexicalRefreshProfile(
        "veil", "producer/runners/leandepviz-exact-names.json", LEXICAL_EXPANSION_WORKFLOW,
        "8cef979a4dbc7e9f879cccaf82538f71a4c611b7",
        "5e871c1c9f756dc4831ed38e030c01f56379bbee7797e2d856708af315556c63",
        "0aef9cfeee7858e31a0b30bbc7394a6bfe2902a9b9ef2b778327a2ad675417b7",
        "81071f68ec2fbf1eb31f86ce5b01b7e6b19fa2fd0808da49c67044842b6812b5",
        "402ca10db2b7b084b274920dcd1ff027893cd69bd89d7ad167630fbd6daf886d",
    ),
    "producer/sources/clrs-lean.json": LexicalRefreshProfile(
        "clrs-lean", "producer/runners/leandepviz-lean436-adapted.json", LEXICAL_EXPANSION_WORKFLOW,
        "8cef979a4dbc7e9f879cccaf82538f71a4c611b7",
        "c76d0ff48d5e5df9097a59334bc54a3a02e27b01a353f95b2371b7db02692709",
        "53d5cca1f2ff0ce8a02fd3f776cb384bba29c61d03dfcba86e62a504d54e6443",
        "330a626b36463b97354271588e49dbbae28659b8e48e410f74a8a621e1f44034",
        "76675b92a53084dd4ddd55fc089a388e43f4ba4f63352add1d7f34c96d0e4536",
    ),
}


def _lexical_refresh_profile(descriptor: str, runner: str) -> LexicalRefreshProfile:
    profile = _LEXICAL_PROFILES.get(descriptor)
    if profile is None or profile.runner != runner:
        raise ValueError("lexical refresh requires a registered corpus and runner")
    return profile


@dataclass(frozen=True)
class LexicalRefreshInputs:
    archive: Path
    receipt: Path


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_line(data: dict[str, object]) -> bytes:
    return (
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    ).encode("utf-8")


def _load_json_object(data: bytes, label: str) -> dict[str, object]:
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid {label} JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise TypeError(f"{label} JSON root must be an object")
    return value


def _package_member_bytes(
    *,
    artifact: Path,
    artifact_member_names: tuple[str, ...],
    replay: bytes,
    consumer_receipt: bytes,
    source_descriptor: bytes,
    runner_config: bytes,
) -> list[tuple[str, bytes]]:
    expected = set(artifact_member_names)
    actual_entries = list(artifact.iterdir())
    actual = {path.name for path in actual_entries}
    if actual != expected:
        extra = sorted(actual - expected)
        missing = sorted(expected - actual)
        raise ValueError(
            f"artifact package member set mismatch: extra={extra} missing={missing}"
        )

    members: list[tuple[str, bytes]] = []
    for name in artifact_member_names:
        path = artifact / name
        if path.is_symlink():
            raise ValueError(f"artifact package refuses symlink: {path}")
        if not path.is_file():
            raise ValueError(f"artifact package member is not a regular file: {path}")
        members.append((f"artifact/{name}", path.read_bytes()))
    members.extend(
        [
            ("consumer-receipt.json", consumer_receipt),
            ("replay.json", replay),
            ("runner.json", runner_config),
            ("source-descriptor.json", source_descriptor),
        ]
    )
    return sorted(members, key=lambda item: item[0])


def _deterministic_tar_gz(members: list[tuple[str, bytes]]) -> bytes:
    tar_buffer = io.BytesIO()
    with tarfile.open(fileobj=tar_buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in members:
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mode = 0o644
            info.mtime = 0
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            tar.addfile(info, io.BytesIO(data))

    compressed = io.BytesIO()
    with gzip.GzipFile(
        filename="",
        mode="wb",
        compresslevel=9,
        fileobj=compressed,
        mtime=0,
    ) as gz:
        gz.write(tar_buffer.getvalue())
    return compressed.getvalue()



def _require_commit(value: object, label: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 40
        or any(ch not in "0123456789abcdef" for ch in value)
    ):
        raise ValueError(f"{label} must be a full lowercase Git commit")
    return value


def _repo_relative(repository_root: Path, path: Path, label: str) -> str:
    root = repository_root.resolve()
    try:
        relative = path.resolve().relative_to(root)
    except ValueError as exc:
        raise ValueError(f"{label} must be inside repository root") from exc
    return relative.as_posix()


def _git_blob(repository_root: Path, commit: str, path: Path, label: str) -> bytes:
    relative = _repo_relative(repository_root, path, label)
    try:
        result = subprocess.run(
            ["git", "-C", str(repository_root), "show", f"{commit}:{relative}"],
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError(f"cannot resolve {label} at accepted repository head") from exc
    return result.stdout


def _validate_output_paths(
    *,
    artifact: Path,
    inputs: tuple[Path, ...],
    archive: Path,
    receipt: Path,
) -> None:
    archive_path = archive.resolve()
    receipt_path = receipt.resolve()
    if archive_path == receipt_path or (archive_path.exists() and receipt_path.exists() and archive_path.samefile(receipt_path)):
        raise ValueError("archive and receipt outputs must be distinct")

    input_paths = {path.resolve() for path in inputs}
    for label, output in (("archive", archive_path), ("receipt", receipt_path)):
        if output in input_paths or (output.exists() and any(p.exists() and output.samefile(p) for p in input_paths)):
            raise ValueError(f"{label} output must not overwrite an input")
        try:
            output.relative_to(artifact.resolve())
        except ValueError:
            pass
        else:
            raise ValueError(f"{label} output must stay outside artifact directory")


def validate_checkpoint_acceptance(
    acceptance, repository_root, source_id, descriptor, runner,
    identity, raw_sha256, receipt_sha256,
):
    """Bind the checkpoint consumer to the recovery plan at its accepted head."""
    head = _require_commit(acceptance["repository_head"], "checkpoint head")
    if acceptance["workflow_ref"] != CHECKPOINT_REF or acceptance["workflow_sha"] != head:
        raise ValueError("checkpoint workflow revision mismatch")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", source_id):
        raise ValueError("invalid checkpoint source ID")
    _git_blob(repository_root, head, repository_root / CHECKPOINT_WORKFLOW, "checkpoint workflow")
    recovery = repository_root / "producer/pilots" / f"{source_id}-recovery.json"
    pins = _load_json_object(_git_blob(repository_root, head, recovery, "recovery pins"), "recovery pins")
    pins = validate_recovery_pins(pins)
    if (pins.get("artifact_identity"), pins.get("raw_sha256"), pins.get("receipt_sha256")) != (identity, raw_sha256, receipt_sha256):
        raise ValueError("checkpoint artifact binding mismatch")
    plan_path = pins.get("plan")
    if not isinstance(plan_path, str) or not re.fullmatch(r"producer/pilots/[A-Za-z0-9_-]+[.]json", plan_path):
        raise ValueError("invalid checkpoint plan path")
    plan = _load_json_object(_git_blob(repository_root, head, repository_root / plan_path, "recovery plan"), "recovery plan")
    if (plan.get("schema"), plan.get("source_descriptor"), plan.get("runner_config")) != ("theseus.native-shard-plan.v1", descriptor, runner):
        raise ValueError("checkpoint plan binding mismatch")


def _verify_lexical_refresh(
    *, inputs: LexicalRefreshInputs, repository_root: Path, artifact: Path,
    source_descriptor: Path, runner_config: Path, replay: bytes, consumer: bytes,
) -> str:
    """Only exact main-pinned, independently qualified corpus generations.

    This is an operator-side package gate, not authority to publish or select.
    No caller-controlled evidence directory or general workflow exception.
    """
    if TYPE_CHECKING:
        from scripts.consume_accepted_release import verify_and_extract_release
        from scripts.verify_lexical_refresh_qualification import verify
    elif __package__:
        from .consume_accepted_release import verify_and_extract_release
        from .verify_lexical_refresh_qualification import verify
    else:
        from consume_accepted_release import verify_and_extract_release
        from verify_lexical_refresh_qualification import verify

    descriptor = _repo_relative(repository_root, source_descriptor, "source descriptor")
    runner = _repo_relative(repository_root, runner_config, "runner config")
    profile = _lexical_refresh_profile(descriptor, runner)
    workflow = _load_json_object(consumer, "consumer receipt").get("workflow")
    if not isinstance(workflow, dict) or workflow.get("workflow_ref") != profile.workflow_ref:
        raise ValueError("lexical refresh requires exact pilot workflow")
    main_head = _require_commit(subprocess.check_output(
        ["git", "rev-parse", "--verify", "refs/remotes/origin/main^{commit}"],
        cwd=repository_root, text=True, timeout=10,
    ).strip(), "evidence head")
    remote = subprocess.check_output(
        ["git", "ls-remote", "--exit-code", "https://github.com/TeaShaman-cyber/theseus-repo-search-lab.git", "refs/heads/main"],
        cwd=repository_root, text=True, timeout=15,
    )
    if remote.strip() != f"{main_head}\trefs/heads/main":
        raise ValueError("stale origin/main; fetch canonical main before packaging")

    def evidence_bytes(name):
        return _git_blob(repository_root, main_head, repository_root / profile.evidence / name, name)

    pins = require_fields(strict_json_loads(evidence_bytes("pins.json").decode()), "refresh pins", {
        "schema", "source_id", "baseline_release_tag", "baseline_fingerprint_sha256",
        "baseline_identity", "candidate_identity", "repository_head", "run_id", "run_attempt",
        "qualification_sha256", "candidate_archive", "qualification_archive", "release_authority",
    })
    if (pins["schema"], pins["source_id"], pins["release_authority"]) != (
        "theseus.lexical-refresh-evidence-pins.v1", profile.source_id, "NONE",
    ):
        raise ValueError("unexpected lexical refresh pins")
    run_head = _require_commit(pins["repository_head"], "qualification run head")
    if run_head != profile.run_head:
        raise ValueError("unexpected lexical qualification revision")
    if (pins["candidate_identity"], pins["qualification_sha256"]) != (
        profile.candidate_identity, profile.qualification_sha256,
    ):
        raise ValueError("unexpected lexical qualification digest or candidate")
    if subprocess.run(["git", "merge-base", "--is-ancestor", profile.run_head, "refs/remotes/origin/main"],
                      cwd=repository_root, check=False, timeout=10).returncode:
        raise ValueError("qualification run head is not in accepted main history")
    _git_blob(repository_root, run_head, repository_root / profile.workflow, "lexical workflow")
    catalog_path = repository_root / "producer/accepted-corpora.json"
    for head in (run_head, main_head):
        catalog = parse_accepted_catalog(strict_json_loads(_git_blob(repository_root, head, catalog_path, "accepted catalog").decode()))
        selected = next((item for item in catalog.corpora if item.source_id == profile.source_id), None)
        if (catalog.release_repository != "TeaShaman-cyber/theseus-repo-search-lab" or selected is None
                or (selected.release_tag, selected.artifact_identity, selected.fingerprint_sha256,
                    selected.source_descriptor, selected.runner_config) != (
                    pins["baseline_release_tag"], pins["baseline_identity"], pins["baseline_fingerprint_sha256"],
                    descriptor, runner)):
            raise ValueError("lexical refresh baseline no longer matches accepted catalog")
    baseline_archive, baseline_receipt = inputs.archive.read_bytes(), inputs.receipt.read_bytes()
    if (_sha256(baseline_archive), _sha256(baseline_receipt)) != (
        profile.archive_sha256, profile.receipt_sha256,
    ):
        raise ValueError("lexical refresh immutable baseline asset digest mismatch")
    with tempfile.TemporaryDirectory(prefix="rs-lexical-package-") as tmp:
        root = Path(tmp)
        archive_snapshot, receipt_snapshot = root / "baseline.tar.gz", root / "baseline.json"
        archive_snapshot.write_bytes(baseline_archive)
        receipt_snapshot.write_bytes(baseline_receipt)
        baseline = verify_and_extract_release(archive=archive_snapshot, receipt=receipt_snapshot,
                                             source_descriptor=source_descriptor, runner_config=runner_config,
                                             dest=root / "baseline")
        if (baseline["artifact_identity"], baseline["fingerprint_sha256"]) != (
            pins["baseline_identity"], pins["baseline_fingerprint_sha256"],
        ):
            raise ValueError("verified baseline does not match refresh pins")
        replay_payload = _load_json_object(replay, "lexical refresh replay")
        if (release_replay_evidence(replay_payload) != baseline["evidence"]
                or replay_payload.get("scientific_authority") != "NONE"):
            raise ValueError("lexical refresh cannot promote scientific evidence")
        evidence = root / "evidence"
        evidence.mkdir()
        for name in ("qualification.json", "parity.json", "coverage.json", "replay.json", "consumer-receipt.json"):
            (evidence / name).write_bytes(evidence_bytes(name))
        if (evidence / "replay.json").read_bytes() != replay or (evidence / "consumer-receipt.json").read_bytes() != consumer:
            raise ValueError("package inputs differ from main-pinned lexical evidence")
        verify(root / "baseline/artifact", artifact, evidence,
               baseline_identity=str(pins["baseline_identity"]), candidate_identity=str(pins["candidate_identity"]),
               repository_head=run_head, run_id=str(pins["run_id"]), run_attempt=str(pins["run_attempt"]),
               qualification_sha256=str(pins["qualification_sha256"]),
               expected_workflow_ref=profile.workflow_ref)
    return profile.workflow_ref


def _validate_consumer_acceptance(
    *,
    data: bytes,
    manifest: object,
    identity: str,
    replay_sha256: str,
    source_descriptor_path: str,
    source_descriptor_sha256: str,
    runner_config_path: str,
    runner_config_sha256: str,
    lexical_refresh_workflow: str | None = None,
) -> dict[str, object]:
    payload = _load_json_object(data, "consumer receipt")
    if payload.get("schema") != "theseus.repo-search-consumer-receipt.v2":
        raise ValueError("unsupported consumer receipt schema")
    if payload.get("result") != "PASS":
        raise ValueError("consumer receipt result must be PASS")

    artifact = payload.get("artifact")
    producer_config = payload.get("producer_config")
    projection = payload.get("projection")
    replay = payload.get("replay")
    workflow = payload.get("workflow")
    if not all(
        isinstance(section, dict)
        for section in (artifact, producer_config, projection, replay, workflow)
    ):
        raise TypeError("consumer receipt sections must be objects")
    assert isinstance(artifact, dict)
    assert isinstance(producer_config, dict)
    assert isinstance(projection, dict)
    assert isinstance(replay, dict)
    assert isinstance(workflow, dict)

    if set(producer_config) != {"source_descriptor", "runner_config"}:
        raise ValueError("consumer receipt producer_config fields mismatch")
    source_evidence = producer_config.get("source_descriptor")
    runner_evidence = producer_config.get("runner_config")
    if not isinstance(source_evidence, dict) or not isinstance(runner_evidence, dict):
        raise TypeError("consumer receipt producer_config entries must be objects")
    if set(source_evidence) != {"path", "sha256"}:
        raise ValueError("consumer receipt source descriptor evidence fields mismatch")
    if set(runner_evidence) != {"path", "sha256"}:
        raise ValueError("consumer receipt runner config evidence fields mismatch")
    if source_evidence != {
        "path": source_descriptor_path,
        "sha256": source_descriptor_sha256,
    }:
        raise ValueError("consumer receipt source descriptor evidence mismatch")
    if runner_evidence != {
        "path": runner_config_path,
        "sha256": runner_config_sha256,
    }:
        raise ValueError("consumer receipt runner config evidence mismatch")

    if artifact.get("identity") != identity:
        raise ValueError("consumer receipt artifact identity mismatch")
    if isinstance(manifest, ArtifactManifestV2):
        source = manifest.source_authority
        expected_archive = {
            "kind": source.kind,
            "url": source.url,
            "sha256": source.sha256,
            "format": source.format,
            "subdir": source.subdir,
        }
        if set(artifact) != {"identity", "name", "source"} or artifact.get("source") != expected_archive:
            raise ValueError("consumer receipt archive source authority mismatch")
    else:
        if not isinstance(manifest, ArtifactManifest):
            raise TypeError("unsupported accepted artifact authority")
        if (
            artifact.get("source_repo"),
            artifact.get("source_commit"),
            artifact.get("source_subdir"),
        ) != (manifest.source_repo, manifest.source_commit, manifest.source_subdir):
            raise ValueError("consumer receipt artifact source mismatch")
    if projection.get("quick_check") != "ok" or projection.get("artifact_identity") != identity:
        raise ValueError("consumer receipt projection acceptance mismatch")
    if (
        replay.get("status") != "PASS"
        or replay.get("artifact_identity") != identity
        or replay.get("sha256") != replay_sha256
    ):
        raise ValueError("consumer receipt replay acceptance mismatch")

    repository_head = _require_commit(
        workflow.get("repository_head"), "consumer receipt repository_head"
    )
    _require_commit(workflow.get("workflow_sha"), "consumer receipt workflow_sha")
    run_id = workflow.get("run_id")
    run_attempt = workflow.get("run_attempt")
    workflow_ref = workflow.get("workflow_ref")
    if not isinstance(run_id, str) or not run_id.isdigit() or not run_id:
        raise ValueError("consumer receipt run_id must be decimal text")
    if not isinstance(run_attempt, str) or not run_attempt.isdigit() or not run_attempt:
        raise ValueError("consumer receipt run_attempt must be decimal text")
    workflow_name = (
        "static-source-producer-smoke.yml"
        if manifest.producer.kind == "source-static-deps"
        else "lean-source-producer-smoke.yml"
    )
    if (
        not isinstance(workflow_ref, str)
        or (f"/.github/workflows/{workflow_name}@" not in workflow_ref
            and not (manifest.producer.kind == "lean-dep-viz" and workflow_ref == CHECKPOINT_REF)
            and not (lexical_refresh_workflow is not None and manifest.producer.kind == "lean-dep-viz" and workflow_ref == lexical_refresh_workflow))
    ):
        raise ValueError("consumer receipt workflow_ref is not the producer acceptance workflow")
    return {
        "repository_head": repository_head,
        "workflow_sha": workflow["workflow_sha"],
        "run_id": run_id,
        "run_attempt": run_attempt,
        "workflow_ref": workflow_ref,
    }


def build_release_package(
    *,
    artifact: Path,
    replay: Path,
    source_descriptor: Path,
    runner_config: Path,
    consumer_receipt: Path,
    repository_root: Path,
    archive: Path,
    receipt: Path,
    source_reference: bool = False,
    lexical_refresh: LexicalRefreshInputs | None = None,
) -> dict[str, object]:
    if lexical_refresh is not None and source_reference:
        raise ValueError("lexical refresh pilot requires full package, not source reference")
    extra_inputs = () if lexical_refresh is None else (lexical_refresh.archive, lexical_refresh.receipt)
    _validate_output_paths(
        artifact=artifact,
        inputs=(replay, source_descriptor, runner_config, consumer_receipt, *extra_inputs),
        archive=archive,
        receipt=receipt,
    )
    manifest = load_artifact(artifact)[0]
    if manifest.producer.kind != "source-static-deps":
        validate_registered_replay_manifest(
            manifest, source_descriptor, runner_path=runner_config
        )

    identity = artifact_identity(manifest)
    replay_bytes = replay.read_bytes()
    replay_payload = _load_json_object(replay_bytes, "replay")
    if replay_payload.get("status") != "PASS":
        raise ValueError("release package requires replay status PASS")
    if replay_payload.get("artifact_identity") != identity:
        raise ValueError("replay artifact identity does not match accepted artifact")
    validate_registered_replay_provenance(
        artifact, manifest, replay_payload.get("provenance")
    )
    replay_evidence = release_replay_evidence(replay_payload)

    authority_path = artifact / "authority-receipt.json"
    authority_bytes = authority_path.read_bytes()
    authority = _load_json_object(authority_bytes, "authority receipt")
    observed = authority.get("observed")
    if not isinstance(observed, dict) or not isinstance(observed.get("lean_toolchain"), str):
        raise TypeError("authority receipt must contain observed lean_toolchain")

    descriptor_bytes = source_descriptor.read_bytes()
    runner_bytes = runner_config.read_bytes()
    descriptor_relative = _repo_relative(
        repository_root, source_descriptor, "source descriptor"
    )
    runner_relative = _repo_relative(repository_root, runner_config, "runner config")
    consumer_receipt_bytes = consumer_receipt.read_bytes()
    members = _package_member_bytes(
        artifact=artifact,
        artifact_member_names=canonical_artifact_member_names(manifest),
        replay=replay_bytes,
        consumer_receipt=consumer_receipt_bytes,
        source_descriptor=descriptor_bytes,
        runner_config=runner_bytes,
    )
    lexical_refresh_workflow = None
    if lexical_refresh is not None:
        # Verify the exact captured members that will be archived, not a second
        # read of an operator's potentially changing input directory.
        with tempfile.TemporaryDirectory(prefix="rs-lexical-candidate-") as tmp:
            snapshot = Path(tmp)
            for name, data in members:
                if name.startswith("artifact/"):
                    (snapshot / Path(name).name).write_bytes(data)
            if load_artifact(snapshot)[0] != manifest:
                raise ValueError("candidate changed during packaging")
            lexical_refresh_workflow = _verify_lexical_refresh(inputs=lexical_refresh, repository_root=repository_root, artifact=snapshot,
                                   source_descriptor=source_descriptor, runner_config=runner_config,
                                   replay=replay_bytes, consumer=consumer_receipt_bytes)
    acceptance = _validate_consumer_acceptance(
        data=consumer_receipt_bytes,
        manifest=manifest,
        identity=identity,
        replay_sha256=_sha256(replay_bytes),
        source_descriptor_path=descriptor_relative,
        source_descriptor_sha256=_sha256(descriptor_bytes),
        runner_config_path=runner_relative,
        runner_config_sha256=_sha256(runner_bytes),
        lexical_refresh_workflow=lexical_refresh_workflow,
    )
    repository_head = str(acceptance["repository_head"])
    expected_static = (
        static_producer_pin(repository_root, repository_head)
        if manifest.producer.kind == "source-static-deps"
        else None
    )
    source = validate_registered_replay_manifest(
        manifest, source_descriptor, runner_path=runner_config,
        expected_static_pin=expected_static,
    )
    if not isinstance(source, (LeanGitSource, LeanArchiveSource)):
        raise TypeError("unsupported accepted source authority")
    if _git_blob(
        repository_root, repository_head, source_descriptor, "source descriptor"
    ) != descriptor_bytes:
        raise ValueError("source descriptor bytes do not match accepted repository head")
    if _git_blob(repository_root, repository_head, runner_config, "runner config") != runner_bytes:
        raise ValueError("runner config bytes do not match accepted repository head")
    if acceptance["workflow_ref"] == CHECKPOINT_REF:
        validate_checkpoint_acceptance(
            acceptance, repository_root, source.source_id,
            descriptor_relative, runner_relative, identity,
            _sha256((artifact / "raw-depgraph.json").read_bytes()), _sha256(authority_bytes),
        )
    manifest_bytes = dict(members)["artifact/manifest.json"]
    if dict(members)["artifact/authority-receipt.json"] != authority_bytes:
        raise ValueError("authority receipt changed during packaging")

    fingerprint_payload: dict[str, object] = {
        "schema": FINGERPRINT_SCHEMA,
        "source_descriptor_sha256": _sha256(descriptor_bytes),
        "runner_config_sha256": _sha256(runner_bytes),
        "authority_receipt_sha256": _sha256(authority_bytes),
        "artifact_manifest_sha256": _sha256(manifest_bytes),
        "artifact_identity": identity,
        "replay_sha256": _sha256(replay_bytes),
        "consumer_receipt_sha256": _sha256(consumer_receipt_bytes),
        "accepted_repository_head": repository_head,
    }
    fingerprint_sha256 = _sha256(_json_line(fingerprint_payload))

    if source_reference:
        if not isinstance(source, LeanGitSource) or not isinstance(manifest, ArtifactManifest):
            raise ValueError("Git source reference requires Git artifact")
        validate_git_reference(manifest, source)
        members = [(name, data) for name, data in members if name != "artifact/sources.jsonl"]
    package_bytes = _deterministic_tar_gz(members)
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.write_bytes(package_bytes)

    if isinstance(source, LeanGitSource):
        source_receipt: dict[str, object] = {
            "sha256": _sha256(descriptor_bytes),
            "source_id": source.source_id,
            "repo": source.source_repo,
            "commit": source.source_commit,
            "subdir": source.source_subdir,
        }
    else:
        source_receipt = {
            "sha256": _sha256(descriptor_bytes),
            "source_id": source.source_id,
            "archive": {
                "kind": "archive",
                "url": source.archive_url,
                "sha256": source.archive_sha256,
                "format": source.archive_format,
                "subdir": source.source_subdir,
            },
        }

    receipt_payload: dict[str, object] = {
        "schema": RECEIPT_SCHEMA,
        "source_descriptor": source_receipt,
        "runner_config": {"sha256": _sha256(runner_bytes)},
        "acceptance": {
            "consumer_receipt_sha256": _sha256(consumer_receipt_bytes),
            **acceptance,
        },
        "producer": {
            "kind": manifest.producer.kind,
            "tool_repo": manifest.producer.tool_repo,
            "tool_commit": manifest.producer.tool_commit,
            "tool_hash": manifest.producer.tool_hash,
            "lean_toolchain": observed["lean_toolchain"],
        },
        "artifact": {
            "schema": manifest.schema,
            "identity": identity,
            "manifest_sha256": _sha256(manifest_bytes),
            "authority_receipt_sha256": _sha256(authority_bytes),
        },
        "replay": {
            "status": "PASS",
            "artifact_identity": identity,
            "sha256": _sha256(replay_bytes),
        },
        "evidence": replay_evidence,
        "fingerprint": {
            "schema": FINGERPRINT_SCHEMA,
            "sha256": fingerprint_sha256,
        },
        "package": {
            "format": SOURCE_REFERENCE_FORMAT if source_reference else "tar.gz",
            "sha256": _sha256(package_bytes),
            "size_bytes": len(package_bytes),
            "members": [
                {"path": name, "sha256": _sha256(data), "size_bytes": len(data)}
                for name, data in members
            ],
        },
    }
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_bytes(_json_line(receipt_payload))
    return receipt_payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a deterministic accepted-artifact release package")
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--source-descriptor", type=Path, required=True)
    parser.add_argument("--runner-config", type=Path, required=True)
    parser.add_argument("--consumer-receipt", type=Path, required=True)
    parser.add_argument("--repository-root", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--source-reference", action="store_true")
    parser.add_argument("--lexical-refresh-baseline-archive", type=Path)
    parser.add_argument("--lexical-refresh-baseline-receipt", type=Path)
    args = parser.parse_args()
    if (args.lexical_refresh_baseline_archive is None) != (args.lexical_refresh_baseline_receipt is None):
        parser.error("both lexical refresh baseline assets are required")
    refresh = None if args.lexical_refresh_baseline_archive is None else LexicalRefreshInputs(
        args.lexical_refresh_baseline_archive, args.lexical_refresh_baseline_receipt)
    payload = build_release_package(
        artifact=args.artifact,
        replay=args.replay,
        source_descriptor=args.source_descriptor,
        runner_config=args.runner_config,
        consumer_receipt=args.consumer_receipt,
        repository_root=args.repository_root,
        archive=args.archive,
        receipt=args.receipt,
        source_reference=args.source_reference,
        lexical_refresh=refresh,
    )
    print(json.dumps(payload, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
