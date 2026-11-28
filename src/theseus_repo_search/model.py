from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TypedDict

from .json_contract import require_fields, require_integer, require_string


def _require_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"{field} must be a boolean")
    return value


def _require_optional_str(value: object, field: str) -> str | None:
    if value is None:
        return None
    return require_string(value, field)


class EvidenceGrade(str, Enum):
    ELABORATED_VALUE_DEPENDENCY = "ELABORATED_VALUE_DEPENDENCY"
    ELABORATED_TYPE_DEPENDENCY = "ELABORATED_TYPE_DEPENDENCY"
    COMPILED_REFERENCE = "COMPILED_REFERENCE"
    STATIC_REFERENCE = "STATIC_REFERENCE"
    LEXICAL_HIT = "LEXICAL_HIT"


@dataclass(frozen=True)
class GitAuthority:
    repo: str
    commit: str
    subdir: str

    @property
    def kind(self) -> str:
        return "git"

    @property
    def source_revision(self) -> str:
        return self.commit


@dataclass(frozen=True)
class ArchiveAuthority:
    url: str
    sha256: str
    format: str
    subdir: str

    @property
    def kind(self) -> str:
        return "archive"

    @property
    def source_revision(self) -> str:
        return self.sha256


SourceAuthority = GitAuthority | ArchiveAuthority


def source_authority_from_dict(data: dict[str, object]) -> SourceAuthority:
    kind = require_string(data.get("kind"), "source.kind")
    if kind == "git":
        return GitAuthority(
            repo=require_string(data.get("repo"), "source.repo"),
            commit=require_string(data.get("commit"), "source.commit"),
            subdir=require_string(data.get("subdir"), "source.subdir"),
        )
    if kind == "archive":
        return ArchiveAuthority(
            url=require_string(data.get("url"), "source.url"),
            sha256=require_string(data.get("sha256"), "source.sha256"),
            format=require_string(data.get("format"), "source.format"),
            subdir=require_string(data.get("subdir"), "source.subdir"),
        )
    raise ValueError(f"unsupported source authority kind: {kind}")


@dataclass(frozen=True)
class Node:
    id: str
    full_name: str
    name: str
    kind: str
    module: str
    source_path: str | None
    source_start_line: int | None
    source_end_line: int | None
    source_commit: str

    @classmethod
    def from_lean(
        cls,
        *,
        full_name: str,
        name: str,
        kind: str,
        module: str,
        source_commit: str,
    ) -> Node:
        return cls(
            id=f"lean:{full_name}",
            full_name=full_name,
            name=name,
            kind=kind,
            module=module,
            source_path=None,
            source_start_line=None,
            source_end_line=None,
            source_commit=source_commit,
        )

    @property
    def source_revision(self) -> str:
        return self.source_commit

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "name": self.name,
            "kind": self.kind,
            "module": self.module,
            "source_path": self.source_path,
            "source_start_line": self.source_start_line,
            "source_end_line": self.source_end_line,
            "source_commit": self.source_commit,
        }


@dataclass(frozen=True)
class Edge:
    source_id: str
    target_id: str
    relation: str
    evidence_grade: EvidenceGrade
    producer: str

    def to_dict(self) -> dict[str, object]:
        return {
            "source_id": self.source_id,
            "target_id": self.target_id,
            "relation": self.relation,
            "evidence_grade": self.evidence_grade.value,
            "producer": self.producer,
        }


@dataclass(frozen=True)
class SourceChunk:
    id: str
    source_commit: str
    source_path: str
    source_start_line: int
    source_end_line: int
    declaration_hint: str | None
    text: str
    content_sha256: str

    @property
    def source_revision(self) -> str:
        return self.source_commit

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "source_commit": self.source_commit,
            "source_path": self.source_path,
            "source_start_line": self.source_start_line,
            "source_end_line": self.source_end_line,
            "declaration_hint": self.declaration_hint,
            "text": self.text,
            "content_sha256": self.content_sha256,
        }


@dataclass(frozen=True)
class ArtifactScope:
    root_modules: tuple[str, ...]
    dependency_boundary: str
    exclude_source_prefixes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProducerPin:
    kind: str
    tool_repo: str
    tool_commit: str
    tool_hash: str


_MANIFEST_FIELDS = {"schema", "source", "producer", "scope", "members", "counts"}


class _CommonManifest(TypedDict):
    producer: ProducerPin
    scope: ArtifactScope
    nodes_sha256: str
    edges_sha256: str
    sources_sha256: str | None
    authority_receipt_sha256: str | None
    nodes_count: int
    edges_count: int


def _string_array(value: object, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise TypeError(f"{field} must be an array of strings")
    return tuple(value)


def _member_hash(members: dict[str, object], key: str, *, optional: bool = False) -> str | None:
    field = f"members.{key}"
    member = require_fields(members[key], field, {"sha256"})
    if optional:
        return _require_optional_str(member["sha256"], f"{field}.sha256")
    return require_string(member["sha256"], f"{field}.sha256")


def _common_manifest(data: dict[str, object]) -> _CommonManifest:
    producer = require_fields(data["producer"], "producer", {"kind", "tool_repo", "tool_commit", "tool_hash"})
    scope = require_fields(data["scope"], "scope", {"root_modules", "dependency_boundary"},
                           frozenset({"exclude_source_prefixes"}))
    members = require_fields(data["members"], "members", {"nodes", "edges", "sources"},
                             frozenset({"authority_receipt"}))
    counts = require_fields(data["counts"], "counts", {"nodes", "edges"})
    nodes_count = require_integer(counts["nodes"], "counts.nodes")
    edges_count = require_integer(counts["edges"], "counts.edges")
    if nodes_count < 0 or edges_count < 0:
        raise ValueError("artifact counts must be non-negative")
    nodes_hash = _member_hash(members, "nodes")
    edges_hash = _member_hash(members, "edges")
    assert nodes_hash is not None
    assert edges_hash is not None
    return {
        "producer": ProducerPin(
            kind=require_string(producer["kind"], "producer.kind"),
            tool_repo=require_string(producer["tool_repo"], "producer.tool_repo"),
            tool_commit=require_string(producer["tool_commit"], "producer.tool_commit"),
            tool_hash=require_string(producer["tool_hash"], "producer.tool_hash"),
        ),
        "scope": ArtifactScope(
            root_modules=_string_array(scope["root_modules"], "scope.root_modules"),
            dependency_boundary=require_string(scope["dependency_boundary"], "scope.dependency_boundary"),
            exclude_source_prefixes=_string_array(scope.get("exclude_source_prefixes", []), "scope.exclude_source_prefixes"),
        ),
        "nodes_sha256": nodes_hash,
        "edges_sha256": edges_hash,
        "sources_sha256": _member_hash(members, "sources", optional=True),
        "authority_receipt_sha256": _member_hash(members, "authority_receipt", optional=True)
        if "authority_receipt" in members else None,
        "nodes_count": nodes_count,
        "edges_count": edges_count,
    }


@dataclass(frozen=True)
class ArtifactManifest:
    schema: str
    source_repo: str
    source_commit: str
    source_subdir: str
    producer: ProducerPin
    scope: ArtifactScope
    nodes_sha256: str
    edges_sha256: str
    sources_sha256: str | None
    nodes_count: int
    edges_count: int
    created_from_authoritative_commit: bool
    authority_receipt_sha256: str | None = None

    @property
    def source_authority(self) -> GitAuthority:
        return GitAuthority(
            repo=self.source_repo,
            commit=self.source_commit,
            subdir=self.source_subdir,
        )

    @property
    def source_revision(self) -> str:
        return self.source_commit

    @property
    def created_from_authoritative_source(self) -> bool:
        return self.created_from_authoritative_commit

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "source": {
                "repo": self.source_repo,
                "commit": self.source_commit,
                "subdir": self.source_subdir,
            },
            "producer": {
                "kind": self.producer.kind,
                "tool_repo": self.producer.tool_repo,
                "tool_commit": self.producer.tool_commit,
                "tool_hash": self.producer.tool_hash,
            },
            "scope": {
                "root_modules": list(self.scope.root_modules),
                "dependency_boundary": self.scope.dependency_boundary,
                **({"exclude_source_prefixes": list(self.scope.exclude_source_prefixes)} if self.scope.exclude_source_prefixes else {}),
            },
            "members": {
                "nodes": {"sha256": self.nodes_sha256},
                "edges": {"sha256": self.edges_sha256},
                "sources": {"sha256": self.sources_sha256},
                "authority_receipt": {"sha256": self.authority_receipt_sha256},
            },
            "counts": {
                "nodes": self.nodes_count,
                "edges": self.edges_count,
            },
            "created_from_authoritative_commit": self.created_from_authoritative_commit,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> ArtifactManifest:
        require_fields(data, "manifest", _MANIFEST_FIELDS | {"created_from_authoritative_commit"})
        source = require_fields(data["source"], "source", {"repo", "commit", "subdir"})
        return cls(
            schema=require_string(data["schema"], "schema"),
            source_repo=require_string(source["repo"], "source.repo"),
            source_commit=require_string(source["commit"], "source.commit"),
            source_subdir=require_string(source["subdir"], "source.subdir"),
            created_from_authoritative_commit=_require_bool(
                data["created_from_authoritative_commit"], "created_from_authoritative_commit",
            ),
            **_common_manifest(data),
        )

@dataclass(frozen=True)
class ArtifactManifestV2:
    schema: str
    source_authority: ArchiveAuthority
    producer: ProducerPin
    scope: ArtifactScope
    nodes_sha256: str
    edges_sha256: str
    sources_sha256: str | None
    nodes_count: int
    edges_count: int
    created_from_authoritative_source: bool
    authority_receipt_sha256: str | None = None

    @property
    def source_revision(self) -> str:
        return self.source_authority.source_revision

    def to_dict(self) -> dict[str, object]:
        source = self.source_authority
        return {
            "schema": self.schema,
            "source": {
                "kind": source.kind,
                "url": source.url,
                "sha256": source.sha256,
                "format": source.format,
                "subdir": source.subdir,
            },
            "producer": {
                "kind": self.producer.kind,
                "tool_repo": self.producer.tool_repo,
                "tool_commit": self.producer.tool_commit,
                "tool_hash": self.producer.tool_hash,
            },
            "scope": {
                "root_modules": list(self.scope.root_modules),
                "dependency_boundary": self.scope.dependency_boundary,
                **({"exclude_source_prefixes": list(self.scope.exclude_source_prefixes)} if self.scope.exclude_source_prefixes else {}),
            },
            "members": {
                "nodes": {"sha256": self.nodes_sha256},
                "edges": {"sha256": self.edges_sha256},
                "sources": {"sha256": self.sources_sha256},
                "authority_receipt": {"sha256": self.authority_receipt_sha256},
            },
            "counts": {
                "nodes": self.nodes_count,
                "edges": self.edges_count,
            },
            "created_from_authoritative_source": self.created_from_authoritative_source,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> ArtifactManifestV2:
        require_fields(data, "manifest", _MANIFEST_FIELDS | {"created_from_authoritative_source"})
        source_data = require_fields(data["source"], "source", {"kind", "url", "sha256", "format", "subdir"})
        source = source_authority_from_dict(source_data)
        if not isinstance(source, ArchiveAuthority):
            raise TypeError("repo-index.v2 currently requires archive source authority")
        return cls(
            schema=require_string(data["schema"], "schema"),
            source_authority=source,
            created_from_authoritative_source=_require_bool(
                data["created_from_authoritative_source"], "created_from_authoritative_source",
            ),
            **_common_manifest(data),
        )


ArtifactManifestAny = ArtifactManifest | ArtifactManifestV2
