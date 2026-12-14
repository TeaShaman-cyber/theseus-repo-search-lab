from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import ExitStack, nullcontext
from dataclasses import asdict
from functools import partial
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from .accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
    accepted_catalog_sha256,
    corpus_payload,
    load_accepted_catalog,
)
from .artifact import (
    artifact_identity,
    load_artifact,
    write_archive_artifact_v2,
    write_artifact,
)
from .errors import RepoSearchError
from .generated_source_links import load_source_links
from .graph import GraphResult, dependencies, reverse_dependencies
from .graph import path as graph_path
from .helper_discovery import (
    CONTEXT_DEPTH,
    CONTEXT_MAX_EDGES,
    CONTEXT_TOKEN_BUDGET,
    compose_discovery,
    discovery_graph_seeds,
    validate_discovery_limit,
)
from .helper_evidence_packet import assemble_packet, validate_packet_bounds
from .helper_evidence_selection import (
    ALGORITHMS,
    OBJECTIVES,
    select_evidence,
    validate_selection,
)
from .helper_graph_ranking import rank_branches, validate_ranking_request
from .kusto_query import KustoClient, expand_search_hits, federated_reach, reach
from .local_graph_cache import prepare_catalog_graph
from .model import (
    ArchiveAuthority,
    ArtifactScope,
    Edge,
    EvidenceGrade,
    Node,
    ProducerPin,
)
from .multicorpus import (
    MultiCorpusHit,
    ensure_local_catalog,
    ensure_local_corpus,
    search_local_catalog,
)
from .normalize import normalize_leandepviz
from .overlap import catalog_overlap, scan_catalog_overlap
from .producer_config import (
    LeanArchiveSource,
    LeanGitSource,
    load_lean_archive_source,
    load_lean_source,
)
from .projection import QueryConnection, build_projection, read_projection_provenance
from .query_capabilities import (
    QUERY_DESCRIPTION,
    operation_help,
    query_capabilities,
    query_startup,
)
from .raw_receipt import ReceiptMismatch, verify_graph_receipt
from .retrieval import SearchHit
from .retrieval import context as build_context
from .retrieval import search as search_repo
from .reviewed_source_links import reviewed_source_links
from .search_pages import create_snapshot, read_page
from .sources import (
    bind_manifest_backed_node_sources,
    bind_node_sources,
    filter_manifest_backed_edges,
    scan_lean_sources,
    scan_manifest_backed_lean_sources,
)
from .split_graph_query import SplitGraphConnection, ensure_serving_graph
from .split_turso import materialize_split_search
from .turso_materializer import TursoHttpClient, TursoMaterializer
from .turso_query import connect_corpus, query_graph, search_turso_catalog
from .workbench_freshness import checkout_identity, freshness_report


def _emit(payload: dict[str, object], *, stream=sys.stdout) -> None:
    stream.write(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n")


def _error_payload(exc: RepoSearchError) -> dict[str, object]:
    if exc.code.startswith("BLOCKED_"):
        status = "BLOCKED"
    elif exc.code.startswith("UNAVAILABLE_"):
        status = "UNAVAILABLE"
    elif exc.code.startswith("DEGRADED_"):
        status = "DEGRADED"
    else:
        status = "ERROR"
    return {"status": status, "code": exc.code, "message": str(exc)}


def _error(exc: RepoSearchError) -> int:
    _emit(_error_payload(exc), stream=sys.stderr)
    return 2




def _normalized_github_repo(value: str) -> str | None:
    text = value.strip().removesuffix(".git")
    if text.startswith("https://github.com/"):
        return text[len("https://github.com/"):]
    if text.startswith("git@github.com:"):
        return text[len("git@github.com:"):]
    if text.startswith("ssh://git@github.com/"):
        return text[len("ssh://git@github.com/"):]
    if "/" in text and "://" not in text and "@" not in text:
        return text
    return None


def _git_read(source_root: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(source_root), *args],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            f"source root is not a readable Git checkout: {source_root}",
        ) from exc
    return result.stdout.strip()


def _verify_authoritative_source(
    source_root: Path, *, source_repo: str, source_commit: str, source_subdir: str
) -> None:
    repo_root = Path(_git_read(source_root, "rev-parse", "--show-toplevel")).resolve()
    actual_commit = _git_read(source_root, "rev-parse", "HEAD")
    if actual_commit != source_commit:
        raise RepoSearchError(
            "BLOCKED_SOURCE_MISMATCH",
            f"source commit mismatch: expected {source_commit}, observed {actual_commit}",
        )

    subdir_path = Path(source_subdir) if source_subdir else Path(".")
    if subdir_path.is_absolute() or ".." in subdir_path.parts:
        raise RepoSearchError(
            "BLOCKED_SOURCE_MISMATCH",
            f"invalid source subdir for authoritative binding: {source_subdir}",
        )
    expected_root = (repo_root / subdir_path).resolve()
    if source_root.resolve() != expected_root:
        raise RepoSearchError(
            "BLOCKED_SOURCE_MISMATCH",
            f"source root does not match source subdir: expected {expected_root}, observed {source_root.resolve()}",
        )

    origin = _git_read(repo_root, "remote", "get-url", "origin")
    observed_repo = _normalized_github_repo(origin)
    expected_repo = _normalized_github_repo(source_repo)
    if expected_repo is None or observed_repo != expected_repo:
        raise RepoSearchError(
            "BLOCKED_SOURCE_MISMATCH",
            f"source repository mismatch: expected {source_repo}, observed {origin}",
        )

    relative = source_root.resolve().relative_to(repo_root).as_posix() or "."
    status = _git_read(
        repo_root,
        "status",
        "--porcelain=v1",
        "--untracked-files=no",
        "--",
        relative,
    )
    if status:
        raise RepoSearchError(
            "BLOCKED_SOURCE_MISMATCH",
            "source checkout is dirty inside the authoritative source scope",
        )


def _search_hit_dict(hit: SearchHit) -> dict[str, object]:
    data = asdict(hit)
    grade = data["evidence_grade"]
    if isinstance(grade, EvidenceGrade):
        data["evidence_grade"] = grade.value
    if hit.source_kind == "git":
        data["source_commit"] = data.pop("source_revision")
        data["created_from_authoritative_commit"] = data.pop(
            "created_from_authoritative_source"
        )
        data.pop("source_kind", None)
        data.pop("source_authority", None)
    return data


def _compact_graph_scope(payload: dict[str, object]) -> dict[str, object]:
    # Exact module lists remain in the artifact. Avoid repeating a large closure
    # in every graph response, and make the presentation truncation explicit.
    roots = payload.get("scope_root_modules")
    if isinstance(roots, list) and len(roots) > 32:
        encoded = json.dumps(roots, ensure_ascii=False, separators=(",", ":")).encode()
        payload["scope_root_module_count"] = len(roots)
        payload["scope_root_modules_sha256"] = sha256(encoded).hexdigest()
        payload["scope_root_modules_truncated"] = True
        payload["scope_root_modules"] = roots[:32]
    return payload


def _graph_payload(result) -> dict[str, object]:
    payload: dict[str, object] = {
        "status": ("FOUND" if result.found else "UNKNOWN") if result.complete_within_scope else "DEGRADED",
        "query": result.query,
        "found": result.found,
        "edges": list(result.edges),
        "scope_root_modules": list(result.scope_root_modules),
        "dependency_boundary": result.dependency_boundary,
        "complete_within_scope": result.complete_within_scope,
        "evidence_boundary": result.evidence_boundary,
    }
    if result.source_kind == "git":
        payload["created_from_authoritative_commit"] = (
            result.created_from_authoritative_source
        )
    else:
        payload.update(
            {
                "source_kind": result.source_kind,
                "source_revision": result.source_revision,
                "source_authority": result.source_authority,
                "created_from_authoritative_source": (
                    result.created_from_authoritative_source
                ),
            }
        )
    return _compact_graph_scope(payload)


def _verify_raw_depgraph_receipt(
    receipt_path: Path,
    raw_depgraph_path: Path,
    *,
    source_repo: str,
    source_commit: str,
    source_subdir: str,
    root_modules: tuple[str, ...],
    producer_kind: str,
    producer_tool_repo: str,
    producer_tool_commit: str,
    producer_tool_hash: str,
) -> dict[str, str] | None:
    try:
        return verify_graph_receipt(
            receipt_path.read_bytes(),
            source={"repo": source_repo, "commit": source_commit, "subdir": source_subdir},
            root_modules=root_modules,
            producer=ProducerPin(producer_kind, producer_tool_repo, producer_tool_commit, producer_tool_hash),
            raw_sha256=sha256(raw_depgraph_path.read_bytes()).hexdigest(),
        ).module_source_paths
    except ReceiptMismatch as exc:
        raise RepoSearchError("BLOCKED_SOURCE_MISMATCH", f"raw dependency graph receipt: {exc}") from exc
    except (OSError, UnicodeError, ValueError, TypeError, RecursionError) as exc:
        raise RepoSearchError("BLOCKED_SOURCE_BINDING", f"raw dependency graph receipt: {exc}") from exc


def _verify_archive_raw_depgraph_receipt_bytes(
    receipt_bytes: bytes,
    raw_depgraph_bytes: bytes,
    *,
    source: LeanArchiveSource,
    tree_sha256: str,
    member_manifest_sha256: str,
    producer_kind: str,
    producer_tool_repo: str,
    producer_tool_commit: str,
    producer_tool_hash: str,
) -> None:
    try:
        verify_graph_receipt(
            receipt_bytes,
            source={"kind": "archive", "url": source.archive_url,
                    "sha256": source.archive_sha256, "format": source.archive_format,
                    "subdir": source.source_subdir},
            root_modules=source.root_modules,
            producer=ProducerPin(producer_kind, producer_tool_repo, producer_tool_commit, producer_tool_hash),
            archive=True,
            materialization={"tree_sha256": tree_sha256, "member_manifest_sha256": member_manifest_sha256},
            raw_sha256=sha256(raw_depgraph_bytes).hexdigest(),
        )
    except ReceiptMismatch as exc:
        raise RepoSearchError("BLOCKED_SOURCE_MISMATCH", f"raw dependency graph receipt: {exc}") from exc
    except (UnicodeError, ValueError, TypeError, RecursionError) as exc:
        raise RepoSearchError("BLOCKED_SOURCE_BINDING", f"raw dependency graph receipt: {exc}") from exc


def _verify_archive_raw_depgraph_receipt(
    receipt_path: Path,
    raw_depgraph_path: Path,
    *,
    source: LeanArchiveSource,
    tree_sha256: str,
    member_manifest_sha256: str,
    producer_kind: str,
    producer_tool_repo: str,
    producer_tool_commit: str,
    producer_tool_hash: str,
) -> None:
    try:
        receipt_bytes = receipt_path.read_bytes()
        raw_depgraph_bytes = raw_depgraph_path.read_bytes()
    except OSError as exc:
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            f"cannot read archive raw dependency graph evidence: {exc}",
        ) from exc
    _verify_archive_raw_depgraph_receipt_bytes(
        receipt_bytes,
        raw_depgraph_bytes,
        source=source,
        tree_sha256=tree_sha256,
        member_manifest_sha256=member_manifest_sha256,
        producer_kind=producer_kind,
        producer_tool_repo=producer_tool_repo,
        producer_tool_commit=producer_tool_commit,
        producer_tool_hash=producer_tool_hash,
    )


def _archive_source_identity(source: LeanArchiveSource) -> dict[str, object]:
    return {
        "kind": "archive",
        "url": source.archive_url,
        "sha256": source.archive_sha256,
        "format": source.archive_format,
        "subdir": source.source_subdir,
    }


def _load_archive_materialization_evidence(
    receipt_path: Path,
    member_manifest_path: Path,
    *,
    source: LeanArchiveSource,
    materialization_root: Path,
) -> tuple[str, str]:
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        member_manifest_bytes = member_manifest_path.read_bytes()
        member_manifest = json.loads(member_manifest_bytes.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            f"invalid archive materialization evidence: {exc}",
        ) from exc
    if not isinstance(receipt, dict) or not isinstance(member_manifest, dict):
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            "archive materialization evidence roots must be objects",
        )
    expected_source = _archive_source_identity(source)
    if receipt.get("schema") != "theseus.archive-materialization-receipt.v1":
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            "unsupported archive materialization receipt schema",
        )
    if receipt.get("source") != expected_source:
        raise RepoSearchError(
            "BLOCKED_SOURCE_MISMATCH",
            "archive materialization receipt source mismatch",
        )
    materialized = receipt.get("materialized")
    if not isinstance(materialized, dict):
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            "archive materialization receipt materialized section must be an object",
        )
    tree_sha256 = materialized.get("tree_sha256")
    member_manifest_sha256 = materialized.get("member_manifest_sha256")
    source_root_relative = materialized.get("source_root_relative")
    for label, digest in (
        ("tree_sha256", tree_sha256),
        ("member_manifest_sha256", member_manifest_sha256),
    ):
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(ch not in "0123456789abcdef" for ch in digest)
        ):
            raise RepoSearchError(
                "BLOCKED_SOURCE_BINDING",
                f"archive materialization receipt {label} must be SHA-256 hex",
            )
    expected_root = source.resolve_source_root(materialization_root.resolve())
    expected_relative = expected_root.relative_to(materialization_root.resolve()).as_posix() or "."
    if source_root_relative != expected_relative:
        raise RepoSearchError(
            "BLOCKED_SOURCE_MISMATCH",
            "archive materialization source-root mapping mismatch",
        )
    if sha256(member_manifest_bytes).hexdigest() != member_manifest_sha256:
        raise RepoSearchError(
            "BLOCKED_SOURCE_MISMATCH",
            "archive member manifest digest does not match materialization receipt",
        )
    if member_manifest.get("schema") != "theseus.archive-member-manifest.v1":
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            "unsupported archive member manifest schema",
        )
    if member_manifest.get("source") != expected_source:
        raise RepoSearchError(
            "BLOCKED_SOURCE_MISMATCH",
            "archive member manifest source mismatch",
        )
    if member_manifest.get("source_root_relative") != expected_relative:
        raise RepoSearchError(
            "BLOCKED_SOURCE_MISMATCH",
            "archive member manifest source-root mapping mismatch",
        )
    if not isinstance(tree_sha256, str) or not isinstance(member_manifest_sha256, str):
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            "archive materialization digest types changed after validation",
        )
    return tree_sha256, member_manifest_sha256


def _load_raw_depgraph_bytes(data: bytes) -> dict[str, object]:
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise RepoSearchError(
            "BLOCKED_ARTIFACT_INTEGRITY",
            f"invalid raw dependency graph: {exc}",
        ) from exc
    if not isinstance(value, dict):
        raise RepoSearchError(
            "BLOCKED_ARTIFACT_INTEGRITY",
            "raw dependency graph must be a JSON object",
        )
    return value


def _load_raw_depgraph(path: Path) -> dict[str, object]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RepoSearchError(
            "BLOCKED_ARTIFACT_INTEGRITY",
            f"invalid raw dependency graph: {exc}",
        ) from exc
    if not isinstance(data, dict):
        raise RepoSearchError(
            "BLOCKED_ARTIFACT_INTEGRITY",
            "raw dependency graph must be a JSON object",
        )
    return data


def _cmd_build_artifact(args: argparse.Namespace) -> int:
    module_source_paths: dict[str, str] | None = None
    if args.authoritative_readback:
        _verify_authoritative_source(
            args.source_root,
            source_repo=args.source_repo,
            source_commit=args.source_commit,
            source_subdir=args.source_subdir,
        )
        if not args.lexical_only and args.raw_depgraph_receipt is None:
            raise RepoSearchError(
                "BLOCKED_SOURCE_BINDING",
                "authoritative exact mode requires a bound raw dependency graph receipt",
            )
    root_modules = tuple(args.root_module)
    if args.authoritative_readback and not args.lexical_only:
        module_source_paths = _verify_raw_depgraph_receipt(
            args.raw_depgraph_receipt,
            args.raw_depgraph,
            source_repo=args.source_repo,
            source_commit=args.source_commit,
            source_subdir=args.source_subdir,
            root_modules=root_modules,
            producer_kind=args.producer_kind,
            producer_tool_repo=args.producer_tool_repo,
            producer_tool_commit=args.producer_tool_commit,
            producer_tool_hash=args.producer_tool_hash,
        )
    nodes: list[Node]
    edges: list[Edge]
    if args.lexical_only:
        nodes = []
        edges = []
        producer_kind = "lexical_only"
    else:
        raw = _load_raw_depgraph(args.raw_depgraph)
        nodes, edges = normalize_leandepviz(
            raw,
            source_commit=args.source_commit,
            root_modules=root_modules,
            producer_ref=f"{args.producer_tool_repo}@{args.producer_tool_commit}",
        )
        producer_kind = args.producer_kind

    sources = scan_lean_sources(
        args.source_root,
        source_commit=args.source_commit,
        tracked_only=args.authoritative_readback,
        exclude_prefixes=tuple(args.exclude_source_prefix),
    )
    if module_source_paths is not None and set(module_source_paths) != {n.module for n in nodes}:
        raise RepoSearchError("BLOCKED_SOURCE_BINDING", "module path receipt does not cover exact graph modules")
    if nodes:
        nodes = bind_node_sources(nodes, sources, module_source_paths=module_source_paths)
    authority_receipt = None
    raw_depgraph_bytes = None
    if args.authoritative_readback and not args.lexical_only:
        authority_receipt = args.raw_depgraph_receipt.read_bytes()
        raw_depgraph_bytes = args.raw_depgraph.read_bytes()
    manifest = write_artifact(
        args.out,
        nodes=nodes,
        edges=edges,
        sources=sources,
        source_repo=args.source_repo,
        source_commit=args.source_commit,
        source_subdir=args.source_subdir,
        producer=ProducerPin(
            kind=producer_kind,
            tool_repo=args.producer_tool_repo,
            tool_commit=args.producer_tool_commit,
            tool_hash=args.producer_tool_hash,
        ),
        scope=ArtifactScope(
            root_modules=root_modules,
            dependency_boundary="internal_only",
            exclude_source_prefixes=tuple(args.exclude_source_prefix),
        ),
        created_from_authoritative_commit=args.authoritative_readback,
        authority_receipt=authority_receipt,
        raw_depgraph=raw_depgraph_bytes,
    )
    _emit(
        {
            "status": "BUILT",
            "artifact_identity": artifact_identity(manifest),
            "nodes": manifest.nodes_count,
            "edges": manifest.edges_count,
            "sources": len(sources),
            "out": str(args.out),
        }
    )
    return 0


def _cmd_build_source_artifact(args: argparse.Namespace) -> int:
    source = load_lean_source(args.source)
    if isinstance(source, LeanGitSource):
        return _cmd_build_artifact(
            argparse.Namespace(
                source_root=args.source_root,
                source_repo=source.source_repo,
                source_commit=source.source_commit,
                source_subdir=source.source_subdir,
                root_module=list(source.root_modules),
                exclude_source_prefix=list(source.exclude_source_prefixes),
                producer_kind=args.producer_kind,
                producer_tool_repo=args.producer_tool_repo,
                producer_tool_commit=args.producer_tool_commit,
                producer_tool_hash=args.producer_tool_hash,
                authoritative_readback=True,
                raw_depgraph=args.raw_depgraph,
                lexical_only=False,
                raw_depgraph_receipt=args.raw_depgraph_receipt,
                out=args.out,
            )
        )
    if isinstance(source, LeanArchiveSource):
        if args.materialization_receipt is None or args.member_manifest is None:
            raise RepoSearchError(
                "BLOCKED_SOURCE_BINDING",
                "archive artifact build requires materialization receipt and member manifest",
            )
        return _cmd_build_archive_artifact(
            argparse.Namespace(
                source=args.source,
                materialization_root=args.source_container,
                materialization_receipt=args.materialization_receipt,
                member_manifest=args.member_manifest,
                raw_depgraph=args.raw_depgraph,
                raw_depgraph_receipt=args.raw_depgraph_receipt,
                producer_kind=args.producer_kind,
                producer_tool_repo=args.producer_tool_repo,
                producer_tool_commit=args.producer_tool_commit,
                producer_tool_hash=args.producer_tool_hash,
                out=args.out,
            )
        )
    raise TypeError("unsupported Lean source descriptor type")


def _cmd_build_archive_artifact(args: argparse.Namespace) -> int:
    source = load_lean_archive_source(args.source)
    materialization_root = args.materialization_root.resolve()
    source_root = source.resolve_source_root(materialization_root)
    tree_sha256, member_manifest_sha256 = _load_archive_materialization_evidence(
        args.materialization_receipt,
        args.member_manifest,
        source=source,
        materialization_root=materialization_root,
    )
    try:
        authority_receipt = args.raw_depgraph_receipt.read_bytes()
        raw_depgraph_bytes = args.raw_depgraph.read_bytes()
    except OSError as exc:
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            f"cannot read archive raw dependency graph evidence: {exc}",
        ) from exc
    _verify_archive_raw_depgraph_receipt_bytes(
        authority_receipt,
        raw_depgraph_bytes,
        source=source,
        tree_sha256=tree_sha256,
        member_manifest_sha256=member_manifest_sha256,
        producer_kind=args.producer_kind,
        producer_tool_repo=args.producer_tool_repo,
        producer_tool_commit=args.producer_tool_commit,
        producer_tool_hash=args.producer_tool_hash,
    )
    raw = _load_raw_depgraph_bytes(raw_depgraph_bytes)
    nodes, edges = normalize_leandepviz(
        raw,
        source_commit=source.archive_sha256,
        root_modules=source.root_modules,
        producer_ref=f"{args.producer_tool_repo}@{args.producer_tool_commit}",
    )
    sources = scan_manifest_backed_lean_sources(
        source_root,
        source_revision=source.archive_sha256,
        member_manifest_path=args.member_manifest,
        expected_manifest_sha256=member_manifest_sha256,
        exclude_prefixes=source.exclude_source_prefixes,
    )
    nodes = bind_manifest_backed_node_sources(nodes, sources)
    edges = filter_manifest_backed_edges(edges, nodes)
    manifest = write_archive_artifact_v2(
        args.out,
        nodes=nodes,
        edges=edges,
        sources=sources,
        source_authority=ArchiveAuthority(
            url=source.archive_url,
            sha256=source.archive_sha256,
            format=source.archive_format,
            subdir=source.source_subdir,
        ),
        producer=ProducerPin(
            kind=args.producer_kind,
            tool_repo=args.producer_tool_repo,
            tool_commit=args.producer_tool_commit,
            tool_hash=args.producer_tool_hash,
        ),
        scope=ArtifactScope(
            root_modules=source.root_modules,
            dependency_boundary="internal_only",
            exclude_source_prefixes=source.exclude_source_prefixes,
        ),
        created_from_authoritative_source=True,
        authority_receipt=authority_receipt,
        raw_depgraph=raw_depgraph_bytes,
    )
    _emit(
        {
            "status": "BUILT",
            "artifact_identity": artifact_identity(manifest),
            "nodes": manifest.nodes_count,
            "edges": manifest.edges_count,
            "sources": len(sources),
            "out": str(args.out),
        }
    )
    return 0


def _cmd_verify_artifact(args: argparse.Namespace) -> int:
    manifest, nodes, edges, sources = load_artifact(args.artifact)
    _emit(
        {
            "status": "VERIFIED",
            "artifact_identity": artifact_identity(manifest),
            "nodes": len(nodes),
            "edges": len(edges),
            "sources": len(sources),
            "dependency_boundary": manifest.scope.dependency_boundary,
        }
    )
    return 0


def _cmd_build_index(args: argparse.Namespace) -> int:
    fingerprint = build_projection(args.artifact, args.db)
    _emit({"status": "BUILT", "fingerprint": fingerprint, "db": str(args.db)})
    return 0


def _multicorpus_status(result, *, mode: str) -> str:
    if result.unavailable_corpora:
        if result.searched_corpora == 0:
            return "UNAVAILABLE"
        return "DEGRADED"
    if not result.hits:
        return "UNKNOWN"
    if mode == "evidence" or all(item.hit.match_mode == "exact" for item in result.hits):
        return "FOUND"
    return "CANDIDATE"


def _turso_platform_token(args: argparse.Namespace) -> str | None:
    if args.platform_token_env is None:
        return None
    token = os.environ.get(args.platform_token_env)
    if not token:
        raise RepoSearchError(
            "BLOCKED_TURSO_PLATFORM_AUTH",
            f"environment variable is empty or missing: {args.platform_token_env}",
        )
    return token


def _turso_client(args: argparse.Namespace) -> TursoHttpClient:
    return TursoHttpClient(
        organization=args.organization,
        platform_base_url=args.platform_base_url,
        platform_token=_turso_platform_token(args),
    )


def _cmd_materialize_turso(args: argparse.Namespace) -> int:
    try:
        catalog = load_accepted_catalog(args.catalog)
    except (OSError, TypeError, ValueError) as exc:
        raise RepoSearchError(
            "BLOCKED_ACCEPTED_CATALOG",
            f"accepted corpus catalog invalid: {exc}",
        ) from exc

    item = next((c for c in catalog.corpora if c.source_id == args.source_id), None)
    if item is not None and item.split_projection_sha256 is not None:
        raise RepoSearchError("BLOCKED_PROJECTION_PROFILE", "split projection requires its explicit materializer")
    repository_root = args.catalog.resolve().parent.parent
    state = ensure_local_corpus(
        catalog,
        args.source_id,
        repository_root=repository_root,
        cache_root=args.cache_dir,
    )
    client = _turso_client(args)
    result = TursoMaterializer(client).materialize(
        state,
        group=args.group,
        database=args.database,
        size_limit=args.size_limit,
        token_expiration=args.token_expiration,
    )
    _emit(asdict(result))
    return 0


def _cmd_materialize_split_turso(args: argparse.Namespace) -> int:
    catalog = load_accepted_catalog(args.catalog)
    item = next((c for c in catalog.corpora if c.source_id == args.source_id), None)
    if item is None or item.split_projection_sha256 is None:
        raise RepoSearchError("BLOCKED_PROJECTION_PROFILE", "explicit split catalog pin required")
    _emit(_materialize_selected_split(catalog, item, args, _turso_client(args)))
    return 0


def _materialize_selected_split(catalog: AcceptedCatalog, item: AcceptedCorpus,
                                args: argparse.Namespace, client: TursoHttpClient) -> dict[str, object]:
    executable = getattr(args, "duckdb", None) or os.environ.get("REPO_SEARCH_DUCKDB", "duckdb")
    try:
        prepared = prepare_catalog_graph(catalog, item.source_id,
                                         repository_root=args.catalog.resolve().parent.parent,
                                         cache_root=args.cache_dir, executable=executable)
        split = prepared["split"]
        if not isinstance(split, dict):
            raise TypeError("invalid prepared receipt")
        result = materialize_split_search(item, Path(str(prepared["directory"])),
                                          split["full_projection_fingerprint"], client,
                                          group=args.group)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RepoSearchError("UNAVAILABLE_LOCAL_GRAPH", "split preparation unavailable") from exc
    except (ValueError, TypeError, KeyError) as exc:
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "split preparation or verification failed") from exc
    return {**result, "source_id": item.source_id}


def _cmd_sync_turso_catalog(args: argparse.Namespace) -> int:
    try:
        catalog = load_accepted_catalog(args.catalog)
    except (OSError, TypeError, ValueError) as exc:
        raise RepoSearchError(
            "BLOCKED_ACCEPTED_CATALOG",
            f"accepted corpus catalog invalid: {exc}",
        ) from exc

    repository_root = args.catalog.resolve().parent.parent
    client = _turso_client(args)
    materializer = TursoMaterializer(client)
    results: list[dict[str, object]] = []
    failures: list[dict[str, str]] = []

    for corpus in catalog.corpora:
        try:
            if corpus.split_projection_sha256 is not None:
                results.append(_materialize_selected_split(catalog, corpus, args, client))
                continue
            state = ensure_local_corpus(
                catalog,
                corpus.source_id,
                repository_root=repository_root,
                cache_root=args.cache_dir,
            )
            result = materializer.materialize(
                state,
                group=args.group,
                size_limit=args.size_limit,
                token_expiration=args.token_expiration,
            )
        except RepoSearchError as exc:
            failures.append(
                {
                    "source_id": corpus.source_id,
                    "code": exc.code,
                    "message": str(exc),
                }
            )
            continue
        results.append(asdict(result))

    _emit(
        {
            "status": "READY" if not failures else "DEGRADED",
            "catalog_sha256": accepted_catalog_sha256(catalog),
            "total_corpora": len(catalog.corpora),
            "synced_corpora": len(results),
            "failed_corpora": len(failures),
            "failures": failures,
            "results": results,
        }
    )
    return 0 if not failures else 2


def _cmd_multicorpus_search(args: argparse.Namespace) -> int:
    try:
        catalog = load_accepted_catalog(args.catalog)
    except (OSError, TypeError, ValueError) as exc:
        raise RepoSearchError(
            "BLOCKED_ACCEPTED_CATALOG",
            f"accepted corpus catalog invalid: {exc}",
        ) from exc

    repository_root = args.catalog.resolve().parent.parent
    states, unavailable = ensure_local_catalog(
        catalog,
        repository_root=repository_root,
        cache_root=args.cache_dir,
    )
    result = search_local_catalog(
        states,
        unavailable,
        catalog_sha256=accepted_catalog_sha256(catalog),
        query=args.query,
        limit=args.limit,
        mode=args.mode,
    )
    return _emit_multicorpus_result(args, result)


def _cmd_turso_search(args: argparse.Namespace) -> int:
    try:
        catalog = load_accepted_catalog(args.catalog)
    except (OSError, TypeError, ValueError) as exc:
        raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", f"accepted corpus catalog invalid: {exc}") from exc
    result = search_turso_catalog(catalog, _turso_client(args), query=args.query, limit=args.limit, mode=args.mode)
    return _emit_multicorpus_result(args, result)


def _turso_graph_payload(result: GraphResult | dict[str, object], conn: QueryConnection,
                         item: AcceptedCorpus, catalog: AcceptedCatalog) -> dict[str, object]:
    if isinstance(result, GraphResult):
        payload = _graph_payload(result)
        payload["found"] = result.found
        payload["source_revision"] = result.source_revision
    else:
        payload = result
        provenance = read_projection_provenance(conn)
        payload["source_revision"] = provenance.source_revision
        payload["source_kind"] = provenance.source_kind
    if not payload["complete_within_scope"]:
        payload["status"] = "DEGRADED"
    if item.split_projection_sha256 is not None:
        payload["graph_backend"] = getattr(conn, "graph_backend", "local-duckdb")
        payload["split_projection_sha256"] = item.split_projection_sha256
    return _compact_graph_scope({**payload, "source_id": item.source_id, "artifact_identity": item.artifact_identity,
                                 "catalog_sha256": accepted_catalog_sha256(catalog)})


def _path_context_payload(path: dict[str, object], context: dict[str, object],
                          source: str, target: str, *, depth: int,
                          max_edges: int, token_budget: int) -> dict[str, object]:
    keys = ("source_id", "artifact_identity", "catalog_sha256", "source_revision",
            "split_projection_sha256", "scope_root_modules", "scope_root_module_count",
            "scope_root_modules_sha256", "scope_root_modules_truncated", "dependency_boundary")
    identity = {k: path[k] for k in keys if k in path}
    if any((k in path) != (k in context) or path.get(k) != context.get(k) for k in keys):
        raise RepoSearchError("BLOCKED_QUERY_IDENTITY", "path and target context identity differ")
    if context.get("target_id") != target:
        raise RepoSearchError("BLOCKED_QUERY_IDENTITY", "target context identity differs")
    edges, chunks = path["edges"], context["chunks"]
    if not isinstance(edges, list) or not isinstance(chunks, list):
        raise RepoSearchError("BLOCKED_QUERY_IDENTITY", "malformed path or target chunks")
    if path["found"]:
        cursor = source
        for edge in edges:
            if edge["source_id"] != cursor:
                raise RepoSearchError("BLOCKED_QUERY_IDENTITY", "disconnected path")
            cursor = edge["target_id"]
        if cursor != target:
            raise RepoSearchError("BLOCKED_QUERY_IDENTITY", "path endpoint differs")
    if any(chunk["declaration_id"] != target for chunk in chunks):
        raise RepoSearchError("BLOCKED_QUERY_IDENTITY", "unexpected non-target source chunk")
    if path["status"] == "DEGRADED" or context["status"] != "FOUND" or not chunks:
        status = "DEGRADED"
    elif not path["found"]:
        status = "UNKNOWN"
    else:
        status = "FOUND"
    return {
        "schema": "theseus.repo-search.path-context.v1", "status": status,
        "identity": identity, "source": source, "target": target,
        "bounds": {"path_depth": depth, "path_max_edges": max_edges,
                   "context_depth": 0, "context_token_budget": token_budget},
        "path": {k: v for k, v in path.items() if k not in identity},
        "context": {k: v for k, v in context.items() if k not in identity},
        "boundary": "Bounded indexed path and target source only; not proof or global absence.",
    }


def _turso_graph_query_payload(args: argparse.Namespace, *, catalog: AcceptedCatalog | None = None, postgres=None) -> dict[str, object]:
    if catalog is None:
        try:
            catalog = load_accepted_catalog(args.catalog)
        except (OSError, TypeError, ValueError) as exc:
            raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", f"accepted corpus catalog invalid: {exc}") from exc
    item = next((c for c in catalog.corpora if c.source_id == args.source_id), None)
    if item is None:
        raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "source not in accepted catalog")
    if args.operation in ("rank-branches", "evidence-packet", "select-evidence"):
        validate_ranking_request(args.name, args.candidate, args.depth, args.max_edges)
    if args.operation == "evidence-packet":
        validate_packet_bounds(args.token_budget, args.max_bytes)
    if args.operation == "select-evidence":
        validate_selection(args.objective, args.algorithm, len(args.candidate), args.token_budget, args.max_bytes)
    graph_backend = _workbench_graph_backend()
    if graph_backend == "layerbase" and postgres is None:
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "Layerbase context requires PostgreSQL reader")
    db: Path | None = None
    executable = getattr(args, "duckdb", None) or os.environ.get("REPO_SEARCH_DUCKDB", "duckdb")
    if item.split_projection_sha256 is not None and graph_backend == "local-duckdb":
        cache = Path(os.environ.get("REPO_SEARCH_GRAPH_CACHE", str(Path.home() / ".cache/theseus-repo-search")))
        db = ensure_serving_graph(catalog, item, repository_root=args.catalog.resolve().parent.parent,
                                  cache_root=cache, executable=executable)
    with ExitStack() as stack:
        if postgres is not None:
            if item.split_projection_sha256 is None:
                raise RepoSearchError("UNAVAILABLE_POSTGRES_CORPUS", "PostgreSQL graph requires a split corpus")
            conn: QueryConnection = stack.enter_context(postgres.open(item))
        else:
            conn = connect_corpus(item, _turso_client(args))
        if graph_backend == "layerbase":
            conn = stack.enter_context(_workbench_graph_connection(item, conn))
        elif db is not None:
            conn = stack.enter_context(SplitGraphConnection(conn, db, executable=executable))
        if args.operation == "path-context":
            source = args.name if args.name.startswith("lean:") else "lean:" + args.name
            target = args.target if args.target.startswith("lean:") else "lean:" + args.target
            if not 1 <= args.token_budget <= 4000:
                raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "context token budget must be 1..4000")
            path = query_graph(conn, "path", source, target=target,
                               depth=args.depth, max_edges=args.max_edges)
            context = query_graph(conn, "context", target, depth=0,
                                  token_budget=args.token_budget)
            payload = _path_context_payload(
                _turso_graph_payload(path, conn, item, catalog),
                _turso_graph_payload(context, conn, item, catalog),
                source, target, depth=args.depth, max_edges=args.max_edges,
                token_budget=args.token_budget)
        elif args.operation in ("rank-branches", "evidence-packet", "select-evidence"):
            reverse = query_graph(conn, "rdeps", args.name, depth=args.depth, max_edges=args.max_edges)
            payload = rank_branches(catalog, item.source_id, args.name, args.candidate,
                                    _turso_graph_payload(reverse, conn, item, catalog),
                                    depth=args.depth, max_edges=args.max_edges)
            if args.operation != "rank-branches":
                context = query_graph(conn, "context", args.name, depth=0, token_budget=args.token_budget)
                source = _turso_graph_payload(context, conn, item, catalog)
                if args.operation == "select-evidence":
                    payload = select_evidence(payload, source, objective=args.objective, algorithm=args.algorithm,
                                              source_token_budget=args.token_budget, max_bytes=args.max_bytes)
                else:
                    payload = assemble_packet(payload, source,
                                              source_token_budget=args.token_budget, max_bytes=args.max_bytes)
        else:
            result = query_graph(conn, args.operation, args.name, target=args.target, depth=args.depth,
                                 max_edges=args.max_edges, token_budget=args.token_budget,
                                 source_links_loader=(partial(reviewed_source_links, item)
                                                      if args.operation == "context" else None))
            payload = _turso_graph_payload(result, conn, item, catalog)
    if postgres is not None:
        payload["lexical_backend"] = "postgres"
    return payload


def _cmd_turso_graph(args: argparse.Namespace, *, catalog: AcceptedCatalog | None = None) -> int:
    _emit(_turso_graph_query_payload(args, catalog=catalog))
    return 0


def _federated_hit_payload(item: MultiCorpusHit, identities: dict[str, str]) -> dict[str, object]:
    return {"candidate_id": item.candidate_id, "source_id": item.source_id,
            "local_rank": item.local_rank,
            **({"artifact_identity": identities[item.source_id]} if identities else {}),
            **_search_hit_dict(item.hit)}


def _occurrence_delta(base: dict[str, object], member: dict[str, object]) -> dict[str, object]:
    # Missing fields are distinct from explicit nulls (e.g. archive vs Git provenance).
    result: dict[str, object] = {"overrides": {k: v for k, v in member.items()
                                               if k not in base or base[k] != v}}
    omitted = sorted(base.keys() - member.keys())
    if omitted:
        result["omit"] = omitted
    return result


def _grouped_payload(result, identities: dict[str, str], limit: int) -> dict[str, object]:
    if result.groups is None:
        return {}
    groups = []
    for representative, group in zip(result.hits, result.groups, strict=True):
        base = _federated_hit_payload(representative, identities)
        del base["text"]
        occurrences = []
        for member in group:
            row = _federated_hit_payload(member, identities)
            del row["text"]
            occurrences.append(_occurrence_delta(base, row))
        groups.append({"representative_candidate_id": representative.candidate_id,
                       "occurrence_count": len(group), "occurrences": occurrences})
    return {
        "grouping": {
            "contract": "exact-lexical-text-v1",
            "occurrence_encoding": "representative_delta_v1",
            "candidate_limit_per_corpus": result.candidate_limit_per_corpus or min(50, 3 * limit),
            "candidate_count": result.candidate_count,
            "group_count": result.group_count,
            "returned_group_count": len(result.groups),
            "returned_occurrence_count": sum(map(len, result.groups)),
            "coverage": "bounded_candidates_only",
        },
        "groups": groups,
    }


def _multicorpus_payload(args: argparse.Namespace, result, *, catalog: AcceptedCatalog | None = None) -> dict[str, object]:
    identities = {item.source_id: item.artifact_identity for item in catalog.corpora} if catalog is not None else {}
    return {
        "status": _multicorpus_status(result, mode=args.mode),
        "query": args.query,
        "query_mode": args.mode,
        "catalog_sha256": result.catalog_sha256,
        "searched_corpora": result.searched_corpora,
        **({"source_filter": args.source_id, "backend": "turso"} if catalog is not None else {}),
        "unavailable_corpora": len(result.unavailable_corpora),
        **({"lexical_retry": asdict(result.lexical_retry)} if result.lexical_retry is not None else {}),
        "unavailable": [{k: v for k, v in asdict(item).items() if v is not None}
                        for item in result.unavailable_corpora],
        **(_grouped_payload(result, identities, args.limit) if catalog is not None else {}),
        **({"ranking": {"method": result.ranking,
                        "candidate_limit_per_corpus": result.candidate_limit_per_corpus,
                        "coverage": "bounded_candidates_only"}}
           if result.ranking is not None else {}),
        "hits": [_federated_hit_payload(item, identities) for item in result.hits],
    }


def _emit_multicorpus_result(args: argparse.Namespace, result, *, catalog: AcceptedCatalog | None = None) -> int:
    _emit(_multicorpus_payload(args, result, catalog=catalog))
    return 0


def _agent_kusto_client() -> KustoClient:
    cluster = os.environ.get("REPO_SEARCH_KUSTO_CLUSTER")
    database = os.environ.get("REPO_SEARCH_KUSTO_DATABASE")
    if not cluster or not database:
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "configure Kusto cluster and database")
    return KustoClient(cluster, database)


def _expand_agent_graph(catalog, graph_client, hits, args):
    if not hits:
        return {"graph_status": "NOT_RUN", "graph_seeds": 0, "graphs": [], "graph_unavailable": []}
    try:
        return expand_search_hits(catalog, graph_client(), hits,
                                  depth=args.depth, limit=args.graph_limit, reverse=args.reverse)
    except RepoSearchError as exc:
        return {"graph_status": "UNAVAILABLE", "graphs": [],
                "graph_unavailable": [{"code": exc.code, "message": str(exc)}]}


def _discover_graph(catalog, graph_client, hits, args):
    selected, skipped, unbound = discovery_graph_seeds(
        hits, args.query, {item.source_id: item.artifact_identity for item in catalog.corpora})
    graph = _expand_agent_graph(catalog, graph_client, selected, args)
    graph["graph_unavailable"] = [*graph["graph_unavailable"], *unbound]
    graph["graph_skipped"] = skipped
    graph["graph_enrichment"] = "bound_exact_or_full_literal_coverage"
    if (skipped or unbound) and graph["graph_status"] == "FOUND":
        graph["graph_status"] = "DEGRADED"
    return graph


def agent_search_payload(args: argparse.Namespace, catalog: AcceptedCatalog, *, search_catalog, graph_client, lexical_backend: str = "turso") -> dict[str, object]:
    """Shared bounded lexical/structural retrieval and result contract."""
    structural = args.operation in ("graph-search", "discover")
    automatic = args.operation == "discover" and args.mode == "discovery"
    if automatic:
        args = argparse.Namespace(**{**vars(args), "grouped": True, "ranking": "coverage"})
    if structural and (not 1 <= args.limit <= 10 or not 1 <= args.depth <= 3 or not 1 <= args.graph_limit <= 50):
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "graph-search: limit 1..10, depth 1..3, graph-limit 1..50")
    result = search_catalog(catalog, query=args.query,
                                  limit=args.limit, mode=args.mode, source_id=args.source_id,
                                  grouped=args.grouped, prefer_graph=structural,
                                  **({"ranking": args.ranking} if getattr(args, "ranking", "local-rank") != "local-rank" else {}),
                                  **({"snapshot_budget": args.candidate_budget} if getattr(args, "candidate_budget", None) is not None else {}))
    if structural:
        payload = _multicorpus_payload(args, result, catalog=catalog)
        # Preserve lexical evidence even when graph enrichment is omitted or unavailable.
        graph = (_discover_graph(catalog, graph_client, result.hits, args) if automatic
                 else _expand_agent_graph(catalog, graph_client, result.hits, args))
        if args.grouped:
            graph["graph_coverage"] = "selected_group_representatives_only"
        lexical_status = payload["status"]
        graph_status = graph["graph_status"]
        if result.hits and graph_status != "FOUND":
            payload["status"] = "DEGRADED"
        return {**payload, **graph, "lexical_status": lexical_status, "backend": lexical_backend + "+kusto"}
    return {**_multicorpus_payload(args, result, catalog=catalog), "backend": lexical_backend}



def _workbench_backend() -> str:
    backend = os.environ.get("REPO_SEARCH_LEXICAL_BACKEND", "turso")
    if backend not in ("turso", "postgres"):
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "unknown workbench lexical backend")
    return backend


def _workbench_graph_backend() -> str:
    backend = os.environ.get("REPO_SEARCH_GRAPH_BACKEND", "local-duckdb")
    if backend not in ("local-duckdb", "layerbase") or (
            backend == "layerbase" and _workbench_backend() != "postgres"):
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "invalid workbench graph profile")
    return backend


def _workbench_graph_connection(item: AcceptedCorpus, search: QueryConnection):
    try:
        runtime = import_module("workbench_postgres")
    except ImportError:
        raise RepoSearchError("UNAVAILABLE_REMOTE_GRAPH", "use the governed workbench launcher") from None
    return runtime.workbench_graph_connection(item, search)


def _workbench_postgres_reader(catalog: AcceptedCatalog):
    try:
        runtime = import_module("workbench_postgres")
    except ImportError:
        raise RepoSearchError("UNAVAILABLE_POSTGRES_AUTH", "use the repository workbench launcher with locked PostgreSQL dependencies") from None
    return runtime.configured_workbench_postgres(catalog, os.environ)


def _agent_search_payload(args: argparse.Namespace, catalog: AcceptedCatalog, *, postgres=None) -> dict[str, object]:
    if postgres is not None:
        return agent_search_payload(args, catalog, search_catalog=postgres.search_catalog,
                                    graph_client=_agent_kusto_client, lexical_backend="postgres")
    return agent_search_payload(args, catalog,
        search_catalog=lambda c, **kwargs: search_turso_catalog(c, _turso_client(args), **kwargs),
        graph_client=_agent_kusto_client)

def _workbench_inventory(operation: str, catalog: AcceptedCatalog | None) -> int:
    root = Path(__file__).resolve().parents[2]
    if operation == "freshness":
        result = freshness_report(root, catalog)
        result["lexical_backend"] = _workbench_backend()
        if result["lexical_backend"] == "postgres":
            result["graph_backend"] = _workbench_graph_backend() + " for split entries; kusto for reachability"
        _emit(result)
        return 0 if result["status"] == "CURRENT" else 2
    _emit({**query_startup(catalog, lexical_backend=_workbench_backend(), graph_backend=_workbench_graph_backend()), "checkout": checkout_identity(root),
           "freshness": "NOT_CHECKED; run repo-search query freshness"})
    return 0


def _cmd_agent_query(args: argparse.Namespace) -> int:
    if args.operation == "capabilities":
        _emit(query_capabilities(lexical_backend=_workbench_backend(), graph_backend=_workbench_graph_backend()))
        return 0
    if args.operation == "search-page":
        _emit(read_page(args.snapshot, args.cursor))
        return 0
    if args.operation == "search":
        if (args.snapshot is None) != (args.candidate_budget is None):
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "--snapshot and --candidate-budget must be supplied together")
        if args.snapshot is not None and (args.snapshot.exists() or args.snapshot.is_symlink()):
            raise RepoSearchError("BLOCKED_SEARCH_SNAPSHOT", "snapshot already exists")
    catalog_path = args.catalog or os.environ.get("REPO_SEARCH_CATALOG")
    if not catalog_path:
        if args.operation in ("startup", "freshness"):
            return _workbench_inventory(args.operation, None)
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "set REPO_SEARCH_CATALOG or --catalog")
    args.catalog = Path(catalog_path)
    try:
        catalog = load_accepted_catalog(args.catalog)
    except (OSError, TypeError, ValueError) as exc:
        raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "accepted corpus catalog invalid") from exc
    if args.operation in ("startup", "freshness"):
        return _workbench_inventory(args.operation, catalog)
    if args.operation == "corpora":
        _emit({"status": "FOUND", "availability": "NOT_CHECKED",
               "catalog_sha256": accepted_catalog_sha256(catalog),
               "release_repository": catalog.release_repository,
               "corpora": [corpus_payload(item) for item in catalog.corpora]})
        return 0
    if args.operation == "select-proofs":
        from .retained_proof_selection import select_retained_proofs

        try:
            payload = select_retained_proofs(catalog,args.source_id,args.artifact,args.revision,args.candidate)
        except ValueError as exc:
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS",str(exc)) from exc
        _emit(payload)
        return 0
    if args.operation in ("reach", "reach-all"):
        item = next((c for c in catalog.corpora if c.source_id == getattr(args, "source_id", None)), None)
        if args.operation == "reach" and item is None:
            raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "source not in accepted catalog")
        client = _agent_kusto_client()
        if item is None:
            payload = federated_reach(catalog, client, args.name, depth=args.depth, limit=args.limit, reverse=args.reverse)
        else:
            payload = reach(item, client, args.name, depth=args.depth, limit=args.limit, reverse=args.reverse)
        _emit({**payload, "catalog_sha256": accepted_catalog_sha256(catalog)})
        return 0
    backend = _workbench_backend()
    postgres = _workbench_postgres_reader(catalog) if backend == "postgres" else None
    args.organization = args.organization or os.environ.get("REPO_SEARCH_TURSO_ORGANIZATION")
    if postgres is None and not args.organization:
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "set REPO_SEARCH_TURSO_ORGANIZATION or --organization")
    args.platform_base_url = args.platform_base_url or os.environ.get(
        "REPO_SEARCH_TURSO_PLATFORM_URL", "https://api.turso.tech"
    )
    args.platform_token_env = args.platform_token_env or os.environ.get("REPO_SEARCH_TURSO_TOKEN_ENV")
    if args.operation == "overlap":
        options = {"limit": args.limit, "occurrence_limit": args.occurrences, "raw": args.raw}
        if postgres is not None:
            _emit(scan_catalog_overlap(catalog, postgres.open, backend="postgres", **options))
        else:
            _emit(catalog_overlap(catalog, _turso_client(args), **options))
        return 0
    if args.operation in ("search", "graph-search", "discover"):
        if args.operation == "discover":
            validate_discovery_limit(args.context_limit)
        capture = (import_module("pg_reader.observations").capture_postgres()
                   if postgres is not None else nullcontext(None))
        with capture as observations:
            payload = (_agent_search_payload(args, catalog, postgres=postgres) if postgres is not None
                       else _agent_search_payload(args, catalog))
        pg_summary = observations.receipt() if observations is not None else None
        if args.operation == "discover":
            def read_context(source: str, root: str) -> dict[str, object]:
                context_args = argparse.Namespace(**vars(args))
                context_args.operation = "context"
                context_args.source_id, context_args.name, context_args.target = source, root, None
                context_args.depth, context_args.max_edges = CONTEXT_DEPTH, CONTEXT_MAX_EDGES
                context_args.token_budget = CONTEXT_TOKEN_BUDGET
                try:
                    return _turso_graph_query_payload(context_args, catalog=catalog, **({"postgres": postgres} if postgres is not None else {}))
                except RepoSearchError as exc:
                    return _error_payload(exc)
                except TimeoutError:
                    return _error_payload(RepoSearchError("UNAVAILABLE_LOCAL_GRAPH", "context graph operation timed out"))
                except sqlite3.Error as exc:
                    return _error_payload(RepoSearchError("UNAVAILABLE_PROJECTION", f"SQLite projection unavailable: {exc}"))

            payload = compose_discovery(catalog, payload, read_context, context_limit=args.context_limit)
        if pg_summary is not None:
            payload.update(postgres_retry_count=pg_summary["retry_count"],
                           postgres_observations_status=pg_summary["status"])
        if os.environ.get("REPO_SEARCH_POSTGRES_PROFILE") == "gce-https" and postgres is not None:
            payload["lexical_route"] = "gce-reserve"
        if args.operation == "search" and args.snapshot is not None:
            payload = create_snapshot(args.snapshot, payload, args.limit)
        _emit(payload)
        return 0
    if postgres is not None:
        _emit(_turso_graph_query_payload(args, catalog=catalog, postgres=postgres))
        return 0
    return _cmd_turso_graph(args, catalog=catalog)


def _add_agent_query(subparsers) -> None:
    parser = subparsers.add_parser("query", help="read-only mathematical research (start with query startup)",
                                   description=QUERY_DESCRIPTION)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--duckdb")
    parser.add_argument("--organization")
    parser.add_argument("--platform-base-url")
    parser.add_argument("--platform-token-env")
    parser.set_defaults(func=_cmd_agent_query)
    ops = parser.add_subparsers(dest="operation", required=True)
    ops.add_parser("startup", help=operation_help("startup"), description=operation_help("startup"))
    ops.add_parser("freshness", help=operation_help("freshness"), description=operation_help("freshness"))
    ops.add_parser("capabilities", help=operation_help("capabilities"), description=operation_help("capabilities"))
    ops.add_parser("corpora", help=operation_help("corpora"), description=operation_help("corpora"))
    proofs = ops.add_parser("select-proofs", help=operation_help("select-proofs"),
                            description=operation_help("select-proofs"))
    proofs.add_argument("source_id")
    proofs.add_argument("--artifact", required=True)
    proofs.add_argument("--revision", required=True)
    proofs.add_argument("--candidate", action="append", required=True)
    page = ops.add_parser("search-page", help=operation_help("search-page"), description=operation_help("search-page"))
    page.add_argument("snapshot", type=Path)
    page.add_argument("--cursor", help="exact next_cursor from the previous page; omit to replay first page")
    overlap = ops.add_parser("overlap", help=operation_help("overlap"), description=operation_help("overlap"))
    overlap.add_argument("--limit", type=int, default=20)
    overlap.add_argument("--occurrences", type=int, default=10)
    overlap.add_argument("--raw", action="store_true")
    for operation in ("search", "graph-search"):
        search = ops.add_parser(operation, help=operation_help(operation), description=operation_help(operation))
        search.add_argument("query")
        search.add_argument("--source", dest="source_id")
        search.add_argument("--limit", type=int, default=10 if operation == "search" else 5)
        search.add_argument("--mode", choices=("discovery", "evidence"), default="discovery")
        search.add_argument("--grouped", action="store_true", help="group exact lexical text before final limit; retain occurrence provenance")
        if operation == "search":
            search.add_argument("--snapshot", type=Path, help="explicit new local file for the fixed result roster")
            search.add_argument("--candidate-budget", type=int, help="per-corpus snapshot candidate budget 1..50; limit is page size")
            search.add_argument("--ranking", choices=("local-rank", "coverage"), default="local-rank",
                                help="experimental common term coverage (discovery only)")
        if operation == "graph-search":
            search.add_argument("--depth", type=int, default=2)
            search.add_argument("--graph-limit", type=int, default=30)
            search.add_argument("--reverse", action="store_true")
    discover = ops.add_parser("discover", help=operation_help("discover"), description=operation_help("discover"))
    discover.add_argument("query")
    discover.add_argument("--source", dest="source_id")
    discover.add_argument("--mode", choices=("discovery", "evidence"), default="discovery")
    discover.add_argument("--context-limit", type=int, choices=(1, 2), default=2)
    discover.set_defaults(limit=5, depth=2, graph_limit=30, reverse=False, grouped=False)
    for operation in ("reach", "reach-all"):
        graph_reach = ops.add_parser(operation, help=operation_help(operation), description=operation_help(operation))
        if operation == "reach":
            graph_reach.add_argument("source_id")
        graph_reach.add_argument("name")
        graph_reach.add_argument("--depth", type=int, default=3)
        graph_reach.add_argument("--limit", type=int, default=100)
        graph_reach.add_argument("--reverse", action="store_true")
    for operation in ("rank-branches", "evidence-packet", "select-evidence"):
        rank = ops.add_parser(operation, help=operation_help(operation), description=operation_help(operation))
        rank.add_argument("source_id")
        rank.add_argument("name", help="exact target Lean ID")
        rank.add_argument("--candidate", action="append", required=True, help="exact candidate Lean ID; repeatable")
        rank.add_argument("--depth", type=int, default=3)
        rank.add_argument("--max-edges", type=int, default=200)
        if operation != "rank-branches":
            rank.add_argument("--token-budget", type=int, default=4000)
            rank.add_argument("--max-bytes", type=int, default=32768)
        if operation == "select-evidence":
            rank.add_argument("--objective", choices=OBJECTIVES, required=True)
            rank.add_argument("--algorithm", choices=ALGORITHMS, required=True)
    for op in ("deps", "rdeps", "path", "context", "path-context"):
        graph = ops.add_parser(op, help=operation_help(op), description=operation_help(op))
        graph.add_argument("source_id")
        graph.add_argument("name")
        if op in ("path", "path-context"):
            graph.add_argument("target")
        else:
            graph.set_defaults(target=None)
        graph.add_argument("--depth", type=int, default=5 if op in ("path", "path-context") else 1)
        graph.add_argument("--max-edges", type=int, default=200)
        if op in ("context", "path-context"):
            graph.add_argument("--token-budget", type=int, default=4000)
        else:
            graph.set_defaults(token_budget=4000)


def _cmd_search(args: argparse.Namespace) -> int:
    hits = search_repo(args.db, args.query, limit=args.limit, mode=args.mode)
    if not hits:
        status = "UNKNOWN"
    elif args.mode == "evidence" or all(hit.match_mode == "exact" for hit in hits):
        status = "FOUND"
    else:
        status = "CANDIDATE"
    _emit(
        {
            "status": status,
            "query": args.query,
            "query_mode": args.mode,
            "hits": [_search_hit_dict(hit) for hit in hits],
        }
    )
    return 0


def _cmd_deps(args: argparse.Namespace) -> int:
    _emit(_graph_payload(dependencies(args.db, args.name, depth=args.depth)))
    return 0


def _cmd_rdeps(args: argparse.Namespace) -> int:
    _emit(_graph_payload(reverse_dependencies(args.db, args.name, depth=args.depth)))
    return 0


def _cmd_path(args: argparse.Namespace) -> int:
    _emit(
        _graph_payload(
            graph_path(args.db, args.source, args.target, max_depth=args.max_depth)
        )
    )
    return 0


def _cmd_context(args: argparse.Namespace) -> int:
    if (args.source_links is None) != (args.source_links_sha256 is None):
        raise RepoSearchError("BLOCKED_SOURCE_LINK_INTEGRITY", "source link file and independently trusted SHA-256 must be supplied together")
    links = None
    if args.source_links is not None:
        links = load_source_links(args.source_links, expected_sha256=args.source_links_sha256)
    payload = build_context(
        args.db,
        args.name,
        depth=args.depth,
        token_budget=args.token_budget,
        source_links=links,
    )
    _emit(_compact_graph_scope(payload))
    return 0


def _add_build_artifact(subparsers) -> None:
    parser = subparsers.add_parser("build-artifact")
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--source-repo", required=True)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--source-subdir", required=True)
    parser.add_argument("--root-module", action="append", required=True)
    parser.add_argument("--exclude-source-prefix", action="append", default=[])
    parser.add_argument("--producer-kind", required=True)
    parser.add_argument("--producer-tool-repo", required=True)
    parser.add_argument("--producer-tool-commit", required=True)
    parser.add_argument("--producer-tool-hash", required=True)
    parser.add_argument("--authoritative-readback", action="store_true")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--raw-depgraph", type=Path)
    mode.add_argument("--lexical-only", action="store_true")
    parser.add_argument("--raw-depgraph-receipt", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.set_defaults(func=_cmd_build_artifact)


def _add_build_source_artifact(subparsers) -> None:
    parser = subparsers.add_parser("build-source-artifact")
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--source-container", type=Path, required=True)
    parser.add_argument("--materialization-receipt", type=Path)
    parser.add_argument("--member-manifest", type=Path)
    parser.add_argument("--raw-depgraph", type=Path, required=True)
    parser.add_argument("--raw-depgraph-receipt", type=Path, required=True)
    parser.add_argument("--producer-kind", required=True)
    parser.add_argument("--producer-tool-repo", required=True)
    parser.add_argument("--producer-tool-commit", required=True)
    parser.add_argument("--producer-tool-hash", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.set_defaults(func=_cmd_build_source_artifact)


def _add_build_archive_artifact(subparsers) -> None:
    parser = subparsers.add_parser("build-archive-artifact")
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--materialization-root", type=Path, required=True)
    parser.add_argument("--materialization-receipt", type=Path, required=True)
    parser.add_argument("--member-manifest", type=Path, required=True)
    parser.add_argument("--raw-depgraph", type=Path, required=True)
    parser.add_argument("--raw-depgraph-receipt", type=Path, required=True)
    parser.add_argument("--producer-kind", required=True)
    parser.add_argument("--producer-tool-repo", required=True)
    parser.add_argument("--producer-tool-commit", required=True)
    parser.add_argument("--producer-tool-hash", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.set_defaults(func=_cmd_build_archive_artifact)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="repo-search")
    subparsers = parser.add_subparsers(dest="command", required=True)
    _add_agent_query(subparsers)
    _add_build_artifact(subparsers)
    _add_build_source_artifact(subparsers)
    _add_build_archive_artifact(subparsers)

    verify = subparsers.add_parser("verify-artifact")
    verify.add_argument("--artifact", type=Path, required=True)
    verify.set_defaults(func=_cmd_verify_artifact)

    index = subparsers.add_parser("build-index")
    index.add_argument("--artifact", type=Path, required=True)
    index.add_argument("--db", type=Path, required=True)
    index.set_defaults(func=_cmd_build_index)

    turso = subparsers.add_parser("materialize-turso")
    turso.add_argument("--catalog", type=Path, required=True)
    turso.add_argument("--cache-dir", type=Path, required=True)
    turso.add_argument("--source-id", required=True)
    turso.add_argument("--organization", required=True)
    turso.add_argument("--group", required=True)
    turso.add_argument("--database")
    turso.add_argument("--size-limit")
    turso.add_argument("--token-expiration", default="15m")
    turso.add_argument(
        "--platform-base-url",
        default="https://api.turso.tech",
    )
    turso.add_argument(
        "--platform-token-env",
        help="environment variable containing the Turso Platform API token",
    )
    turso.set_defaults(func=_cmd_materialize_turso)

    split_turso = subparsers.add_parser("materialize-split-turso")
    for option in ("--catalog", "--cache-dir"):
        split_turso.add_argument(option, type=Path, required=True)
    for option in ("--source-id", "--organization", "--group"):
        split_turso.add_argument(option, required=True)
    split_turso.add_argument("--platform-base-url", default="https://api.turso.tech")
    split_turso.add_argument("--platform-token-env")
    split_turso.add_argument("--duckdb", default="duckdb")
    split_turso.set_defaults(func=_cmd_materialize_split_turso)

    turso_sync = subparsers.add_parser("sync-turso-catalog")
    turso_sync.add_argument("--catalog", type=Path, required=True)
    turso_sync.add_argument("--cache-dir", type=Path, required=True)
    turso_sync.add_argument("--organization", required=True)
    turso_sync.add_argument("--group", required=True)
    turso_sync.add_argument("--duckdb")
    turso_sync.add_argument("--size-limit")
    turso_sync.add_argument("--token-expiration", default="15m")
    turso_sync.add_argument(
        "--platform-base-url",
        default="https://api.turso.tech",
    )
    turso_sync.add_argument(
        "--platform-token-env",
        help="environment variable containing the Turso Platform API token",
    )
    turso_sync.set_defaults(func=_cmd_sync_turso_catalog)

    multicorpus_search = subparsers.add_parser("multicorpus-search")
    multicorpus_search.add_argument("--catalog", type=Path, required=True)
    multicorpus_search.add_argument("--cache-dir", type=Path, required=True)
    multicorpus_search.add_argument("--query", required=True)
    multicorpus_search.add_argument("--limit", type=int, default=20)
    multicorpus_search.add_argument(
        "--mode", choices=("discovery", "evidence"), default="discovery"
    )
    multicorpus_search.set_defaults(func=_cmd_multicorpus_search)

    turso_search = subparsers.add_parser("turso-search")
    turso_search.add_argument("--catalog", type=Path, required=True)
    turso_search.add_argument("--organization", required=True)
    turso_search.add_argument("--platform-base-url", default="https://api.turso.tech")
    turso_search.add_argument("--platform-token-env")
    turso_search.add_argument("--query", required=True)
    turso_search.add_argument("--limit", type=int, default=20)
    turso_search.add_argument("--mode", choices=("discovery", "evidence"), default="discovery")
    turso_search.set_defaults(func=_cmd_turso_search)

    turso_graph = subparsers.add_parser("turso-graph")
    turso_graph.add_argument("--catalog", type=Path, required=True)
    turso_graph.add_argument("--organization", required=True)
    turso_graph.add_argument("--platform-base-url", default="https://api.turso.tech")
    turso_graph.add_argument("--platform-token-env")
    turso_graph.add_argument("--source-id", required=True)
    turso_graph.add_argument("--operation", choices=("deps", "rdeps", "path", "context"), required=True)
    turso_graph.add_argument("--name", required=True)
    turso_graph.add_argument("--target")
    turso_graph.add_argument("--depth", type=int, default=1)
    turso_graph.add_argument("--max-edges", type=int, default=200)
    turso_graph.add_argument("--token-budget", type=int, default=4000)
    turso_graph.add_argument("--duckdb")
    turso_graph.set_defaults(func=_cmd_turso_graph)

    search = subparsers.add_parser("search")
    search.add_argument("--db", type=Path, required=True)
    search.add_argument("--query", required=True)
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--mode", choices=("discovery", "evidence"), default="discovery")
    search.set_defaults(func=_cmd_search)

    for command, handler in (("deps", _cmd_deps), ("rdeps", _cmd_rdeps)):
        graph = subparsers.add_parser(command)
        graph.add_argument("--db", type=Path, required=True)
        graph.add_argument("--name", required=True)
        graph.add_argument("--depth", type=int, default=1)
        graph.set_defaults(func=handler)

    path_parser = subparsers.add_parser("path")
    path_parser.add_argument("--db", type=Path, required=True)
    path_parser.add_argument("--source", required=True)
    path_parser.add_argument("--target", required=True)
    path_parser.add_argument("--max-depth", type=int, default=5)
    path_parser.set_defaults(func=_cmd_path)

    context_parser = subparsers.add_parser("context")
    context_parser.add_argument("--db", type=Path, required=True)
    context_parser.add_argument("--name", required=True)
    context_parser.add_argument("--depth", type=int, default=1)
    context_parser.add_argument("--token-budget", type=int, default=4000)
    context_parser.add_argument("--source-links", type=Path, help="opt-in reviewed generated-source sidecar")
    context_parser.add_argument("--source-links-sha256", help="independently trusted SHA-256 of the sidecar")
    context_parser.set_defaults(func=_cmd_context)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except RepoSearchError as exc:
        return _error(exc)
    except sqlite3.Error as exc:
        return _error(
            RepoSearchError(
                "UNAVAILABLE_PROJECTION",
                f"SQLite projection unavailable: {exc}",
            )
        )
