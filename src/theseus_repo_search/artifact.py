from __future__ import annotations

import json
import os
import shutil
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from .errors import RepoSearchError
from .json_contract import (
    require_fields,
    require_integer,
    require_string,
    strict_json_loads,
)
from .lake_module_paths import MODULE_PATH_RECEIPT_SCHEMA, validate_module_source_paths
from .model import (
    ArchiveAuthority,
    ArtifactManifest,
    ArtifactManifestAny,
    ArtifactManifestV2,
    ArtifactScope,
    Edge,
    EvidenceGrade,
    Node,
    ProducerPin,
    SourceChunk,
)
from .normalize import normalize_leandepviz
from .sharding import validate_shard_receipt_entries
from .sources import (
    bind_manifest_backed_node_sources,
    bind_node_sources,
    filter_manifest_backed_edges,
    lean_module_source_path,
)

SCHEMA = "theseus.repo-index.v1"
V2_SCHEMA = "theseus.repo-index.v2"

_DEPENDENCY_GRADE_BY_RELATION = {
    "type_dependency": EvidenceGrade.ELABORATED_TYPE_DEPENDENCY,
    "value_dependency": EvidenceGrade.ELABORATED_VALUE_DEPENDENCY,
    "compiled_reference": EvidenceGrade.COMPILED_REFERENCE,
    "static_reference": EvidenceGrade.STATIC_REFERENCE,
}


def _json_line(data: dict[str, object]) -> bytes:
    return (
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    ).encode("utf-8")


def _canonical_json(data: dict[str, object]) -> bytes:
    return json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _sha256(data: bytes) -> str:
    return sha256(data).hexdigest()


def _write_jsonl(path: Path, rows: Iterable[dict[str, object]]) -> str:
    data = b"".join(_json_line(row) for row in rows)
    path.write_bytes(data)
    return _sha256(data)


def artifact_identity(manifest: ArtifactManifestAny) -> str:
    if isinstance(manifest, ArtifactManifestV2):
        source = manifest.source_authority
        payload: dict[str, object] = {
            "schema": manifest.schema,
            "source": {
                "kind": source.kind,
                "url": source.url,
                "sha256": source.sha256,
                "format": source.format,
                "subdir": source.subdir,
            },
            "producer": {
                "kind": manifest.producer.kind,
                "tool_repo": manifest.producer.tool_repo,
                "tool_commit": manifest.producer.tool_commit,
                "tool_hash": manifest.producer.tool_hash,
            },
            "scope": {
                "root_modules": list(manifest.scope.root_modules),
                "dependency_boundary": manifest.scope.dependency_boundary,
                **({"exclude_source_prefixes": list(manifest.scope.exclude_source_prefixes)} if manifest.scope.exclude_source_prefixes else {}),
            },
            "created_from_authoritative_source": manifest.created_from_authoritative_source,
            "members": {
                "nodes": {"sha256": manifest.nodes_sha256},
                "edges": {"sha256": manifest.edges_sha256},
                "sources": {"sha256": manifest.sources_sha256},
                "authority_receipt": {"sha256": manifest.authority_receipt_sha256},
            },
        }
        return _sha256(_canonical_json(payload))

    payload = {
        "schema": manifest.schema,
        "source": {
            "repo": manifest.source_repo,
            "commit": manifest.source_commit,
            "subdir": manifest.source_subdir,
        },
        "producer": {
            "kind": manifest.producer.kind,
            "tool_repo": manifest.producer.tool_repo,
            "tool_commit": manifest.producer.tool_commit,
            "tool_hash": manifest.producer.tool_hash,
        },
        "scope": {
            "root_modules": list(manifest.scope.root_modules),
            "dependency_boundary": manifest.scope.dependency_boundary,
            **({"exclude_source_prefixes": list(manifest.scope.exclude_source_prefixes)} if manifest.scope.exclude_source_prefixes else {}),
        },
        "created_from_authoritative_commit": manifest.created_from_authoritative_commit,
        "members": {
            "nodes": {"sha256": manifest.nodes_sha256},
            "edges": {"sha256": manifest.edges_sha256},
            "sources": {"sha256": manifest.sources_sha256},
            "authority_receipt": {"sha256": manifest.authority_receipt_sha256},
        },
    }
    return _sha256(_canonical_json(payload))


def canonical_artifact_member_names(manifest: ArtifactManifestAny) -> tuple[str, ...]:
    members = ["manifest.json", "nodes.jsonl", "edges.jsonl"]
    if manifest.sources_sha256 is not None:
        members.append("sources.jsonl")
    if manifest.authority_receipt_sha256 is not None:
        members.extend(("authority-receipt.json", "raw-depgraph.json"))
    return tuple(sorted(members))


def _write_artifact_contents(
    out_dir: Path,
    *,
    nodes: Sequence[Node],
    edges: Sequence[Edge],
    sources: Sequence[SourceChunk] | None,
    source_repo: str,
    source_commit: str,
    source_subdir: str,
    producer: ProducerPin,
    scope: ArtifactScope,
    created_from_authoritative_commit: bool,
    authority_receipt: bytes | None = None,
    raw_depgraph: bytes | None = None,
) -> ArtifactManifest:
    out_dir.mkdir(parents=True, exist_ok=True)

    sorted_nodes = sorted(nodes, key=lambda node: node.id)
    sorted_edges = sorted(
        edges,
        key=lambda edge: (
            edge.source_id,
            edge.target_id,
            edge.relation,
            edge.producer,
        ),
    )
    sorted_sources = None
    if sources is not None:
        sorted_sources = sorted(
            sources,
            key=lambda chunk: (chunk.source_path, chunk.source_start_line, chunk.id),
        )

    nodes_sha256 = _write_jsonl(
        out_dir / "nodes.jsonl", (node.to_dict() for node in sorted_nodes)
    )
    edges_sha256 = _write_jsonl(
        out_dir / "edges.jsonl", (edge.to_dict() for edge in sorted_edges)
    )

    sources_path = out_dir / "sources.jsonl"
    if sorted_sources is None:
        sources_sha256 = None
    else:
        sources_sha256 = _write_jsonl(
            sources_path, (chunk.to_dict() for chunk in sorted_sources)
        )

    authority_receipt_sha256 = None
    if authority_receipt is not None:
        (out_dir / "authority-receipt.json").write_bytes(authority_receipt)
        authority_receipt_sha256 = _sha256(authority_receipt)
    if raw_depgraph is not None:
        (out_dir / "raw-depgraph.json").write_bytes(raw_depgraph)

    manifest = ArtifactManifest(
        schema=SCHEMA,
        source_repo=source_repo,
        source_commit=source_commit,
        source_subdir=source_subdir,
        producer=producer,
        scope=scope,
        nodes_sha256=nodes_sha256,
        edges_sha256=edges_sha256,
        sources_sha256=sources_sha256,
        nodes_count=len(sorted_nodes),
        edges_count=len(sorted_edges),
        created_from_authoritative_commit=created_from_authoritative_commit,
        authority_receipt_sha256=authority_receipt_sha256,
    )
    (out_dir / "manifest.json").write_bytes(_json_line(manifest.to_dict()))
    return manifest


def _node_v2_dict(node: Node) -> dict[str, object]:
    data = node.to_dict()
    data["source_revision"] = data.pop("source_commit")
    return data


def _source_v2_dict(chunk: SourceChunk) -> dict[str, object]:
    data = chunk.to_dict()
    data["source_revision"] = data.pop("source_commit")
    return data


def _write_archive_artifact_v2_contents(
    out_dir: Path,
    *,
    nodes: Sequence[Node],
    edges: Sequence[Edge],
    sources: Sequence[SourceChunk] | None,
    source_authority: ArchiveAuthority,
    producer: ProducerPin,
    scope: ArtifactScope,
    created_from_authoritative_source: bool,
    authority_receipt: bytes | None = None,
    raw_depgraph: bytes | None = None,
) -> ArtifactManifestV2:
    has_authority_evidence = authority_receipt is not None and raw_depgraph is not None
    if created_from_authoritative_source != has_authority_evidence:
        raise _integrity(
            "archive authoritative-source state must match receipt v3/raw graph presence"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    sorted_nodes = sorted(nodes, key=lambda node: node.id)
    sorted_edges = sorted(
        edges,
        key=lambda edge: (
            edge.source_id,
            edge.target_id,
            edge.relation,
            edge.producer,
        ),
    )
    sorted_sources = None if sources is None else sorted(
        sources, key=lambda chunk: (chunk.source_path, chunk.source_start_line, chunk.id)
    )
    nodes_sha256 = _write_jsonl(
        out_dir / "nodes.jsonl", (_node_v2_dict(node) for node in sorted_nodes)
    )
    edges_sha256 = _write_jsonl(
        out_dir / "edges.jsonl", (edge.to_dict() for edge in sorted_edges)
    )
    sources_sha256 = None
    if sorted_sources is not None:
        sources_sha256 = _write_jsonl(
            out_dir / "sources.jsonl",
            (_source_v2_dict(chunk) for chunk in sorted_sources),
        )
    authority_receipt_sha256 = None
    if authority_receipt is not None:
        (out_dir / "authority-receipt.json").write_bytes(authority_receipt)
        authority_receipt_sha256 = _sha256(authority_receipt)
    if raw_depgraph is not None:
        (out_dir / "raw-depgraph.json").write_bytes(raw_depgraph)
    manifest = ArtifactManifestV2(
        schema=V2_SCHEMA,
        source_authority=source_authority,
        producer=producer,
        scope=scope,
        nodes_sha256=nodes_sha256,
        edges_sha256=edges_sha256,
        sources_sha256=sources_sha256,
        nodes_count=len(sorted_nodes),
        edges_count=len(sorted_edges),
        created_from_authoritative_source=created_from_authoritative_source,
        authority_receipt_sha256=authority_receipt_sha256,
    )
    (out_dir / "manifest.json").write_bytes(_json_line(manifest.to_dict()))
    return manifest


def write_archive_artifact_v2(
    out_dir: Path,
    *,
    nodes: Sequence[Node],
    edges: Sequence[Edge],
    sources: Sequence[SourceChunk] | None,
    source_authority: ArchiveAuthority,
    producer: ProducerPin,
    scope: ArtifactScope,
    created_from_authoritative_source: bool = False,
    authority_receipt: bytes | None = None,
    raw_depgraph: bytes | None = None,
) -> ArtifactManifestV2:
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(
        tempfile.mkdtemp(prefix=f".{out_dir.name}.tmp-", dir=out_dir.parent)
    )
    try:
        manifest = _write_archive_artifact_v2_contents(
            staged,
            nodes=nodes,
            edges=edges,
            sources=sources,
            source_authority=source_authority,
            producer=producer,
            scope=scope,
            created_from_authoritative_source=created_from_authoritative_source,
            authority_receipt=authority_receipt,
            raw_depgraph=raw_depgraph,
        )
        load_artifact(staged)
        _publish_artifact_directory(staged, out_dir)
        return manifest
    finally:
        if staged.exists():
            shutil.rmtree(staged, ignore_errors=True)


def _publish_artifact_directory(staged: Path, out_dir: Path) -> None:
    if out_dir.exists():
        try:
            has_entries = any(out_dir.iterdir())
        except OSError as exc:
            raise _integrity(f"cannot inspect artifact output path: {out_dir}") from exc
        if has_entries:
            raise _integrity(
                "published artifacts are immutable; choose a new output path"
            )
    os.replace(staged, out_dir)


def write_artifact(
    out_dir: Path,
    *,
    nodes: Sequence[Node],
    edges: Sequence[Edge],
    sources: Sequence[SourceChunk] | None,
    source_repo: str,
    source_commit: str,
    source_subdir: str,
    producer: ProducerPin,
    scope: ArtifactScope,
    created_from_authoritative_commit: bool,
    authority_receipt: bytes | None = None,
    raw_depgraph: bytes | None = None,
) -> ArtifactManifest:
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staged = Path(
        tempfile.mkdtemp(prefix=f".{out_dir.name}.tmp-", dir=out_dir.parent)
    )
    try:
        manifest = _write_artifact_contents(
            staged,
            nodes=nodes,
            edges=edges,
            sources=sources,
            source_repo=source_repo,
            source_commit=source_commit,
            source_subdir=source_subdir,
            producer=producer,
            scope=scope,
            created_from_authoritative_commit=created_from_authoritative_commit,
            authority_receipt=authority_receipt,
            raw_depgraph=raw_depgraph,
        )
        load_artifact(staged)
        _publish_artifact_directory(staged, out_dir)
        return manifest
    finally:
        if staged.exists():
            shutil.rmtree(staged, ignore_errors=True)


def _integrity(message: str) -> RepoSearchError:
    return RepoSearchError("BLOCKED_ARTIFACT_INTEGRITY", message)



def _validate_authority_receipt_bytes(data: bytes, manifest: ArtifactManifestAny) -> str:
    try:
        receipt = strict_json_loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise _integrity(f"invalid authority receipt: {exc}") from exc
    if not isinstance(receipt, dict):
        raise _integrity("invalid authority receipt: root must be an object")
    if isinstance(manifest, ArtifactManifestV2):
        try:
            source = receipt["source"]
            materialization = receipt["materialization"]
            scope = receipt["scope"]
            producer = receipt["producer"]
            observed = receipt["observed"]
            raw = receipt["raw_depgraph"]
            if receipt.get("schema") != "theseus.raw-depgraph-receipt.v3":
                raise ValueError("unsupported schema")
            if not all(
                isinstance(x, dict)
                for x in (source, materialization, scope, producer, observed, raw)
            ):
                raise TypeError("receipt sections must be objects")
            authority = manifest.source_authority
            expected_source = {
                "kind": "archive",
                "url": authority.url,
                "sha256": authority.sha256,
                "format": authority.format,
                "subdir": authority.subdir,
            }
            if source != expected_source:
                raise ValueError("source mismatch")
            if scope != {"root_modules": list(manifest.scope.root_modules)}:
                raise ValueError("scope mismatch")
            expected_producer = {
                "kind": manifest.producer.kind,
                "tool_repo": manifest.producer.tool_repo,
                "tool_commit": manifest.producer.tool_commit,
                "tool_hash": manifest.producer.tool_hash,
            }
            if producer != expected_producer:
                raise ValueError("producer mismatch")
            lean_toolchain = observed.get("lean_toolchain")
            if (
                set(observed) != {"lean_toolchain"}
                or not isinstance(lean_toolchain, str)
                or not lean_toolchain.strip()
            ):
                raise ValueError("invalid observed lean_toolchain")
            if set(materialization) != {"tree_sha256", "member_manifest_sha256"}:
                raise ValueError("invalid materialization evidence fields")
            for label in ("tree_sha256", "member_manifest_sha256"):
                digest = materialization.get(label)
                if (
                    not isinstance(digest, str)
                    or len(digest) != 64
                    or any(ch not in "0123456789abcdef" for ch in digest)
                ):
                    raise ValueError(f"invalid {label}")
            raw_sha = raw.get("sha256")
            if (
                set(raw) != {"sha256"}
                or not isinstance(raw_sha, str)
                or len(raw_sha) != 64
                or any(ch not in "0123456789abcdef" for ch in raw_sha)
            ):
                raise ValueError("invalid raw depgraph hash")
            return raw_sha
        except (KeyError, TypeError, ValueError) as exc:
            raise _integrity(
                f"authority receipt does not match artifact manifest: {exc}"
            ) from exc
    try:
        source = receipt["source"]
        scope = receipt["scope"]
        producer = receipt["producer"]
        observed = receipt["observed"]
        raw = receipt["raw_depgraph"]
        schema = receipt.get("schema")
        if schema == "theseus.raw-depgraph-receipt.v4":
            if set(receipt) != {"schema", "source", "scope", "producer", "observed", "raw_depgraph", "shards"}:
                raise ValueError("sharded receipt has unexpected fields")
            validate_shard_receipt_entries(receipt["shards"])
        elif schema == MODULE_PATH_RECEIPT_SCHEMA:
            if set(receipt) != {"schema", "source", "scope", "producer", "observed", "raw_depgraph", "module_source_paths"}:
                raise ValueError("module path receipt has unexpected fields")
            validate_module_source_paths(receipt["module_source_paths"])
        elif schema != "theseus.raw-depgraph-receipt.v2":
            raise ValueError("unsupported schema")
        if not all(isinstance(x, dict) for x in (source, scope, producer, observed, raw)):
            raise TypeError("receipt sections must be objects")
        expected_source = {
            "repo": manifest.source_repo,
            "commit": manifest.source_commit,
            "subdir": manifest.source_subdir,
        }
        if source != expected_source:
            raise ValueError("source mismatch")
        if scope != {"root_modules": list(manifest.scope.root_modules)}:
            raise ValueError("scope mismatch")
        expected_producer = {
            "kind": manifest.producer.kind,
            "tool_repo": manifest.producer.tool_repo,
            "tool_commit": manifest.producer.tool_commit,
            "tool_hash": manifest.producer.tool_hash,
        }
        if producer != expected_producer:
            raise ValueError("producer mismatch")
        lean_toolchain = observed.get("lean_toolchain")
        if set(observed) != {"lean_toolchain"} or not isinstance(lean_toolchain, str) or not lean_toolchain.strip():
            raise ValueError("invalid observed lean_toolchain")
        raw_sha = raw.get("sha256")
        if set(raw) != {"sha256"} or not isinstance(raw_sha, str) or len(raw_sha) != 64 or any(ch not in "0123456789abcdef" for ch in raw_sha):
            raise ValueError("invalid raw depgraph hash")
        return raw_sha
    except (KeyError, TypeError, ValueError) as exc:
        raise _integrity(f"authority receipt does not match artifact manifest: {exc}") from exc

def _read_jsonl(path: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            value = strict_json_loads(line)
            if not isinstance(value, dict):
                raise ValueError("JSONL row is not an object")  # noqa: TRY004 -- normalized to artifact-integrity error below
            rows.append(value)
    except (OSError, UnicodeError, ValueError) as exc:
        raise _integrity(f"invalid artifact member {path.name}: {exc}") from exc
    return rows


def _optional_str(data: dict[str, object], key: str) -> str | None:
    value = data[key]
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{key} must be a string or null")
    return value


def _optional_int(data: dict[str, object], key: str) -> int | None:
    value = data[key]
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{key} must be an integer or null")
    return value


def _node_from_dict(data: dict[str, object], *, revision_key: str) -> Node:
    forbidden_key = "source_revision" if revision_key == "source_commit" else "source_commit"
    if forbidden_key in data:
        raise TypeError(f"{forbidden_key} is not valid for this artifact schema")
    require_fields(data, "node", {"id", "full_name", "name", "kind", "module", "source_path", "source_start_line", "source_end_line", revision_key})
    return Node(
        id=require_string(data["id"], "id"),
        full_name=require_string(data["full_name"], "full_name"),
        name=require_string(data["name"], "name"),
        kind=require_string(data["kind"], "kind"),
        module=require_string(data["module"], "module"),
        source_path=_optional_str(data, "source_path"),
        source_start_line=_optional_int(data, "source_start_line"),
        source_end_line=_optional_int(data, "source_end_line"),
        source_commit=require_string(data[revision_key], revision_key),
    )


def _edge_from_dict(data: dict[str, object]) -> Edge:
    require_fields(data, "edge", {"source_id", "target_id", "relation", "evidence_grade", "producer"})
    return Edge(
        source_id=require_string(data["source_id"], "source_id"),
        target_id=require_string(data["target_id"], "target_id"),
        relation=require_string(data["relation"], "relation"),
        evidence_grade=EvidenceGrade(require_string(data["evidence_grade"], "evidence_grade")),
        producer=require_string(data["producer"], "producer"),
    )


def _source_from_dict(data: dict[str, object], *, revision_key: str) -> SourceChunk:
    forbidden_key = "source_revision" if revision_key == "source_commit" else "source_commit"
    if forbidden_key in data:
        raise TypeError(f"{forbidden_key} is not valid for this artifact schema")
    require_fields(data, "source", {"id", revision_key, "source_path", "source_start_line", "source_end_line", "declaration_hint", "text", "content_sha256"})
    return SourceChunk(
        id=require_string(data["id"], "id"),
        source_commit=require_string(data[revision_key], revision_key),
        source_path=require_string(data["source_path"], "source_path"),
        source_start_line=require_integer(data["source_start_line"], "source_start_line"),
        source_end_line=require_integer(data["source_end_line"], "source_end_line"),
        declaration_hint=_optional_str(data, "declaration_hint"),
        text=require_string(data["text"], "text"),
        content_sha256=require_string(data["content_sha256"], "content_sha256"),
    )


def load_artifact(
    path: Path,
) -> tuple[ArtifactManifestAny, list[Node], list[Edge], list[SourceChunk]]:
    try:
        manifest_data = strict_json_loads((path / "manifest.json").read_text(encoding="utf-8"))
        if not isinstance(manifest_data, dict):
            raise ValueError("manifest is not an object")  # noqa: TRY004 -- normalized to artifact-integrity error below
        schema = manifest_data.get("schema")
        if schema == SCHEMA:
            manifest: ArtifactManifestAny = ArtifactManifest.from_dict(manifest_data)
        elif schema == V2_SCHEMA:
            manifest = ArtifactManifestV2.from_dict(manifest_data)
        else:
            raise ValueError(f"unsupported schema: {schema}")
    except (OSError, UnicodeError, KeyError, TypeError, ValueError, AssertionError) as exc:
        raise _integrity(f"invalid manifest: {exc}") from exc
    if manifest.producer.kind == "olean-export-deps-preview" and manifest.created_from_authoritative_source:
        raise _integrity("preview producer cannot claim authoritative corpus acceptance")
    if manifest.scope.dependency_boundary != "internal_only":
        raise _integrity(
            f"unsupported dependency boundary: {manifest.scope.dependency_boundary}"
        )
    if (
        manifest.created_from_authoritative_source
        and manifest.producer.kind != "lexical_only"
        and manifest.authority_receipt_sha256 is None
    ):
        raise _integrity("authoritative artifact requires authority receipt")
    raw_depgraph_path = path / "raw-depgraph.json"
    if (
        manifest.created_from_authoritative_source
        and manifest.producer.kind != "lexical_only"
        and not raw_depgraph_path.is_file()
    ):
        raise _integrity("authoritative exact artifact requires raw dependency graph member")

    members = (
        ("nodes.jsonl", manifest.nodes_sha256),
        ("edges.jsonl", manifest.edges_sha256),
    )
    for filename, expected_hash in members:
        member_path = path / filename
        try:
            actual_hash = _sha256(member_path.read_bytes())
        except OSError as exc:
            raise _integrity(f"missing artifact member: {filename}") from exc
        if actual_hash != expected_hash:
            raise _integrity(f"hash mismatch for {filename}")

    sources_path = path / "sources.jsonl"
    if manifest.sources_sha256 is None:
        if sources_path.exists():
            raise _integrity("sources.jsonl present but manifest marks it absent")
    else:
        try:
            actual_sources_hash = _sha256(sources_path.read_bytes())
        except OSError as exc:
            raise _integrity("missing artifact member: sources.jsonl") from exc
        if actual_sources_hash != manifest.sources_sha256:
            raise _integrity("hash mismatch for sources.jsonl")

    authority_receipt_path = path / "authority-receipt.json"
    receipt_raw_sha: str | None = None
    module_source_paths: dict[str, str] | None = None
    if manifest.authority_receipt_sha256 is None:
        if authority_receipt_path.exists():
            raise _integrity("authority-receipt.json present but manifest marks it absent")
    else:
        try:
            authority_receipt_bytes = authority_receipt_path.read_bytes()
        except OSError as exc:
            raise _integrity("missing artifact member: authority-receipt.json") from exc
        actual_receipt_hash = _sha256(authority_receipt_bytes)
        if actual_receipt_hash != manifest.authority_receipt_sha256:
            raise _integrity("hash mismatch for authority-receipt.json")
        receipt_raw_sha = _validate_authority_receipt_bytes(authority_receipt_bytes, manifest)
        receipt = strict_json_loads(authority_receipt_bytes.decode("utf-8"))
        if isinstance(receipt, dict) and receipt.get("schema") == MODULE_PATH_RECEIPT_SCHEMA:
            if not manifest.created_from_authoritative_source or manifest.producer.kind == "lexical_only":
                raise _integrity("module path receipt requires authoritative exact artifact")
            module_source_paths = validate_module_source_paths(receipt["module_source_paths"])
        try:
            raw_depgraph_bytes = raw_depgraph_path.read_bytes()
        except OSError as exc:
            raise _integrity("missing artifact member: raw-depgraph.json") from exc
        if _sha256(raw_depgraph_bytes) != receipt_raw_sha:
            raise _integrity("raw dependency graph member hash does not match authority receipt")

    try:
        revision_key = "source_commit" if manifest.schema == SCHEMA else "source_revision"
        nodes = [
            _node_from_dict(row, revision_key=revision_key)
            for row in _read_jsonl(path / "nodes.jsonl")
        ]
        edges = [_edge_from_dict(row) for row in _read_jsonl(path / "edges.jsonl")]
        sources = [] if manifest.sources_sha256 is None else [
            _source_from_dict(row, revision_key=revision_key)
            for row in _read_jsonl(sources_path)
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise _integrity(f"invalid artifact record: {exc}") from exc

    if len(nodes) != manifest.nodes_count:
        raise _integrity("node count mismatch")
    if len(edges) != manifest.edges_count:
        raise _integrity("edge count mismatch")

    node_id_list = [node.id for node in nodes]
    if len(set(node_id_list)) != len(node_id_list):
        raise _integrity("duplicate node id")
    for node in nodes:
        if not node.id.startswith("lean:") or not node.id.removeprefix("lean:"):
            raise _integrity(f"non-canonical Lean node id: {node.id}")
        if not node.full_name:
            raise _integrity(f"non-canonical Lean full name: {node.id}")
        if node.id != f"lean:{node.full_name}":
            raise _integrity(f"node id/full-name mismatch: {node.id}")
        if node.full_name != node.name and not node.full_name.endswith(f".{node.name}"):
            raise _integrity(f"node full-name/short-name mismatch: {node.id}")
    edge_keys = [
        (edge.source_id, edge.target_id, edge.relation, edge.producer)
        for edge in edges
    ]
    if len(set(edge_keys)) != len(edge_keys):
        raise _integrity("duplicate edge")
    source_ids = [chunk.id for chunk in sources]
    if len(set(source_ids)) != len(source_ids):
        raise _integrity("duplicate source id")

    if any(node.source_revision != manifest.source_revision for node in nodes):
        raise _integrity("node source commit mismatch")
    for node in nodes:
        if not any(
            node.module == root or node.module.startswith(f"{root}.")
            for root in manifest.scope.root_modules
        ):
            raise _integrity(
                f"node outside declared root-module scope: {node.id} ({node.module})"
            )
    if any(chunk.source_revision != manifest.source_revision for chunk in sources):
        raise _integrity("source chunk commit mismatch")
    for chunk in sources:
        if chunk.source_start_line < 1 or chunk.source_end_line < chunk.source_start_line:
            raise _integrity(f"invalid source range: {chunk.id}")
        if _sha256(chunk.text.encode("utf-8")) != chunk.content_sha256:
            raise _integrity(f"source chunk content hash mismatch: {chunk.id}")

    if module_source_paths is not None:
        if set(module_source_paths) != {node.module for node in nodes}:
            raise _integrity("module path receipt does not cover exact graph modules")
        # Rebind from unbound nodes; existing locations are never accepted as input.
        unbound = [replace(node, source_path=None, source_start_line=None, source_end_line=None)
                   for node in nodes]
        if bind_node_sources(unbound, sources, module_source_paths=module_source_paths) != nodes:
            raise _integrity("module path receipt source binding mismatch")

    source_binding_counts: dict[tuple[str, int, int, str], int] = {}
    for chunk in sources:
        if chunk.declaration_hint is None:
            continue
        key = (
            chunk.source_path,
            chunk.source_start_line,
            chunk.source_end_line,
            chunk.declaration_hint,
        )
        source_binding_counts[key] = source_binding_counts.get(key, 0) + 1

    for node in nodes:
        location = (node.source_path, node.source_start_line, node.source_end_line)
        present = tuple(value is not None for value in location)
        if any(present) and not all(present):
            raise _integrity(f"partial node source location: {node.id}")
        if (
            isinstance(manifest, ArtifactManifestV2)
            and manifest.created_from_authoritative_source
            and not all(present)
        ):
            raise _integrity(f"authoritative archive node lacks source binding: {node.id}")
        if all(present):
            source_path = node.source_path
            source_start_line = node.source_start_line
            source_end_line = node.source_end_line
            if source_path is None or source_start_line is None or source_end_line is None:
                raise _integrity(f"partial node source location: {node.id}")
            if source_start_line < 1 or source_end_line < source_start_line:
                raise _integrity(f"invalid node source range: {node.id}")
            expected_source_path = (
                lean_module_source_path(node.module) if module_source_paths is None
                else module_source_paths[node.module]
            )
            if source_path != expected_source_path:
                raise _integrity(f"node source location mismatch: {node.id}")
            if sources and not (
                isinstance(manifest, ArtifactManifestV2)
                and manifest.created_from_authoritative_source
            ):
                matching_bindings = sum(
                    source_binding_counts.get(
                        (source_path, source_start_line, source_end_line, hint), 0
                    )
                    for hint in {node.name, node.full_name}
                )
                if matching_bindings != 1:
                    raise _integrity(f"node source location mismatch: {node.id}")

    if isinstance(manifest, ArtifactManifestV2) and manifest.created_from_authoritative_source:
        try:
            rebound_nodes = bind_manifest_backed_node_sources(nodes, sources)
        except RepoSearchError as exc:
            raise _integrity(f"archive node source binding mismatch: {exc}") from exc
        observed_bindings = [
            (node.id, node.source_path, node.source_start_line, node.source_end_line)
            for node in nodes
        ]
        expected_bindings = [
            (node.id, node.source_path, node.source_start_line, node.source_end_line)
            for node in rebound_nodes
        ]
        if observed_bindings != expected_bindings:
            raise _integrity("authoritative archive nodes do not match manifest-backed source binding")

    if manifest.created_from_authoritative_source and manifest.producer.kind != "lexical_only":
        try:
            raw_value = strict_json_loads(raw_depgraph_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as exc:
            raise _integrity(f"invalid raw dependency graph member: {exc}") from exc
        if not isinstance(raw_value, dict):
            raise _integrity("raw dependency graph member must be a JSON object")
        derived_nodes, derived_edges = normalize_leandepviz(
            raw_value,
            source_commit=manifest.source_revision,
            root_modules=manifest.scope.root_modules,
            producer_ref=f"{manifest.producer.tool_repo}@{manifest.producer.tool_commit}",
        )
        if isinstance(manifest, ArtifactManifestV2):
            try:
                derived_nodes = bind_manifest_backed_node_sources(derived_nodes, sources)
            except RepoSearchError as exc:
                raise _integrity(f"raw archive graph source binding mismatch: {exc}") from exc
            derived_edges = filter_manifest_backed_edges(derived_edges, derived_nodes)

        def graph_node_key(node: Node) -> tuple[str, str, str, str, str, str]:
            return (
                node.id, node.full_name, node.name, node.kind, node.module, node.source_commit
            )
        if (
            [graph_node_key(node) for node in derived_nodes]
            != [graph_node_key(node) for node in nodes]
            or derived_edges != edges
        ):
            raise _integrity("normalized graph members do not derive from raw dependency graph")

    node_ids = set(node_id_list)
    expected_edge_producer = (
        f"{manifest.producer.tool_repo}@{manifest.producer.tool_commit}"
    )
    for edge in edges:
        if edge.producer != expected_edge_producer:
            raise _integrity(
                "edge producer mismatch: "
                f"expected {expected_edge_producer}, observed {edge.producer}"
            )
        if (edge.relation == "compiled_reference") != (manifest.producer.kind == "olean-export-deps-preview"):
            raise _integrity("compiled references require the explicitly partial preview producer")
        expected_grade = _DEPENDENCY_GRADE_BY_RELATION.get(edge.relation)
        if expected_grade is None:
            raise _integrity(f"unsupported dependency relation: {edge.relation}")
        if edge.evidence_grade is not expected_grade:
            raise _integrity(
                "relation/evidence mismatch: "
                f"{edge.relation} requires {expected_grade.value}, "
                f"observed {edge.evidence_grade.value}"
            )
        if edge.source_id not in node_ids or edge.target_id not in node_ids:
            raise _integrity("edge endpoint outside node set")

    return manifest, nodes, edges, sources
