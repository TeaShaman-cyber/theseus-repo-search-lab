"""Opt-in, digest-pinned source links for an unchanged Git artifact.

The digest must be supplied by a trusted caller after native evidence review.
Byte consistency is not independent authentication of compiler execution.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path

from .errors import RepoSearchError
from .json_contract import (
    require_fields,
    require_integer,
    require_string,
    strict_json_loads,
)
from .projection import QueryConnection

SCHEMA = "theseus.generated-source-links.v1"
MAX_BYTES = 128 * 1024


def _blocked(message: str) -> RepoSearchError:
    return RepoSearchError("BLOCKED_SOURCE_LINK_INTEGRITY", message)


def _digest(value: object) -> str:
    s = require_string(value, "digest")
    if len(s) != 64 or any(c not in "0123456789abcdef" for c in s):
        raise ValueError("invalid SHA-256")
    return s


def _name(value: object) -> str:
    s = require_string(value, "name")
    if not s or s != s.strip():
        raise ValueError("empty or padded name")
    return s


@dataclass(frozen=True)
class Span:
    start_line: int
    start_column: int
    end_line: int
    end_column: int

    @classmethod
    def parse(cls, raw: object) -> Span:
        fields = require_fields(
            raw, "span", {"start_line", "start_column", "end_line", "end_column"}
        )
        span = cls(**{k: require_integer(v, k) for k, v in fields.items()})
        if (
            min(span.start_line, span.end_line) < 1
            or min(span.start_column, span.end_column) < 0
        ):
            raise ValueError("invalid source coordinates")
        if span.start > span.end:
            raise ValueError("reversed range")
        return span

    @property
    def start(self) -> tuple[int, int]:
        return (self.start_line, self.start_column)

    @property
    def end(self) -> tuple[int, int]:
        return (self.end_line, self.end_column)


@dataclass(frozen=True)
class SourceLink:
    node_id: str
    module: str
    relation: str
    parent_id: str | None
    span: Span
    selection: Span
    source_path: str
    source_file_sha256: str
    chunk_id: str
    chunk_sha256: str

    @classmethod
    def parse(cls, raw: object) -> SourceLink:
        d = require_fields(
            raw,
            "source link",
            {
                "node_id",
                "module",
                "relation",
                "parent_id",
                "span",
                "selection",
                "source_path",
                "source_file_sha256",
                "chunk_id",
                "chunk_sha256",
            },
        )
        node_id, relation = _name(d["node_id"]), _name(d["relation"])
        parent = None if d["parent_id"] is None else _name(d["parent_id"])
        if not node_id.startswith("lean:"):
            raise ValueError("expected exact Lean ID")
        if relation == "compiler_registered_range":
            if parent is not None:
                raise ValueError("direct range must not claim a parent")
        elif relation == "equation_parent_range":
            if (
                parent is None
                or not parent.startswith("lean:")
                or node_id != parent + ".eq_def"
            ):
                raise ValueError("unsupported equation parent identity")
        else:
            raise ValueError("unknown source relation")
        span, selection = Span.parse(d["span"]), Span.parse(d["selection"])
        if not span.start <= selection.start <= selection.end <= span.end:
            raise ValueError("selection outside range")
        return cls(
            node_id,
            _name(d["module"]),
            relation,
            parent,
            span,
            selection,
            _name(d["source_path"]),
            _digest(d["source_file_sha256"]),
            _name(d["chunk_id"]),
            _digest(d["chunk_sha256"]),
        )


@dataclass(frozen=True)
class SourceLinks:
    artifact_identity: str
    source_revision: str
    native_receipt_sha256: str
    sidecar_sha256: str
    links: tuple[SourceLink, ...]

    def verify_projection(
        self, conn: QueryConnection, source_kind: str, revision: str
    ) -> None:
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'artifact_identity'"
        ).fetchone()
        if (
            source_kind != "git"
            or revision != self.source_revision
            or row != (self.artifact_identity,)
        ):
            raise _blocked("source links do not match projection identity and revision")

    def find(self, node_id: str) -> SourceLink | None:
        return next((link for link in self.links if link.node_id == node_id), None)

    def metadata(self, link: SourceLink) -> dict[str, object]:
        return {
            **asdict(link),
            "native_receipt_sha256": self.native_receipt_sha256,
            "sidecar_sha256": self.sidecar_sha256,
            "artifact_identity": self.artifact_identity,
            "source_revision": self.source_revision,
        }


def load_source_links(path: Path, *, expected_sha256: str) -> SourceLinks:
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("source link exceeds size limit")
        if sha256(raw).hexdigest() != _digest(expected_sha256):
            raise ValueError("source link bytes do not match trusted pin")
        d = require_fields(
            strict_json_loads(raw.decode("utf-8")),
            "source links",
            {
                "schema",
                "artifact_identity",
                "source_revision",
                "native_receipt_sha256",
                "links",
            },
        )
        if d["schema"] != SCHEMA or not isinstance(d["links"], list):
            raise ValueError("unsupported source link schema")
        links = tuple(SourceLink.parse(item) for item in d["links"])
        if len({link.node_id for link in links}) != len(links):
            raise ValueError("duplicate source link ID")
        return SourceLinks(
            _digest(d["artifact_identity"]),
            _name(d["source_revision"]),
            _digest(d["native_receipt_sha256"]),
            expected_sha256,
            links,
        )
    except (OSError, ValueError, TypeError) as exc:
        raise _blocked(str(exc)) from exc


def resolve_link_row(
    conn: QueryConnection, node_row: tuple, link: SourceLink, revision: str
) -> tuple:
    node_id, _, path, first, last, node_revision, module = node_row
    if (node_id, node_revision, module) != (link.node_id, revision, link.module):
        raise _blocked("source link node identity, revision or owner mismatch")
    if any(value is not None for value in (path, first, last)):
        raise _blocked("source link cannot replace a recorded source location")
    row = conn.execute(
        "SELECT id, source_commit, source_path, source_start_line, source_end_line, "
        "declaration_hint, text, content_sha256 FROM sources WHERE id = ?",
        (link.chunk_id,),
    ).fetchone()
    if row is None:
        raise _blocked("source link chunk not present")
    _, commit, source_path, start, end, _, body, digest = row
    if (commit, source_path, digest) != (revision, link.source_path, link.chunk_sha256):
        raise _blocked("source link chunk provenance mismatch")
    if not start <= link.span.start_line <= link.span.end_line <= end:
        raise _blocked("compiler range outside source chunk")
    if sha256(body.encode("utf-8")).hexdigest() != digest:
        raise _blocked("source link chunk content mismatch")
    return row[:7]
