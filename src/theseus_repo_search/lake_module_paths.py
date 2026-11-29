"""Validate native Lake :lean facet results against tracked project paths."""
from __future__ import annotations

import subprocess
from pathlib import Path, PurePosixPath

from .errors import RepoSearchError
from .json_contract import strict_json_loads
from .sources import lean_module_source_path


def _blocked(message: str) -> RepoSearchError:
    return RepoSearchError("BLOCKED_SOURCE_BINDING", message)


def read_lake_module_paths(
    stdout: str,
    *,
    modules: tuple[str, ...],
    source_root: Path,
    tracked_paths: set[str],
) -> dict[str, str]:
    """Associate ordered native query results with requested module identities."""
    lines = stdout.splitlines()
    if not modules or len(set(modules)) != len(modules) or len(lines) != len(modules):
        raise _blocked("Lake module query cardinality mismatch")
    root = source_root.resolve()
    result: dict[str, str] = {}
    used: set[str] = set()
    for module, line in zip(modules, lines, strict=True):
        try:
            raw = strict_json_loads(line)
        except ValueError as exc:
            raise _blocked("invalid Lake module path JSON") from exc
        if not isinstance(raw, str) or not raw or any(c in raw for c in "\x00\r\n\\"):
            raise _blocked("Lake module path must be a nonempty POSIX path")
        path = Path(raw)
        if ".." in path.parts:
            raise _blocked("Lake module path contains traversal")
        candidate = root / path
        try:
            relative = candidate.relative_to(root).as_posix()
        except ValueError as exc:
            raise _blocked("Lake module path outside verified source root") from exc
        if candidate.resolve() != candidate or not candidate.is_file():
            raise _blocked("Lake module path not a regular non-aliased file")
        suffix = PurePosixPath(lean_module_source_path(module)).parts
        if PurePosixPath(relative).parts[-len(suffix):] != suffix:
            raise _blocked("Lake module identity and source path disagree")
        if relative not in tracked_paths or relative in used:
            raise _blocked("Lake module path untracked or repeated")
        used.add(relative)
        result[module] = relative
    return result


MODULE_PATH_RECEIPT_SCHEMA = "theseus.raw-depgraph-receipt.v5"
NATIVE_SHARD_RECEIPT_SCHEMA = "theseus.raw-depgraph-receipt.v6"
MODULE_PATH_RECEIPT_SCHEMAS = (MODULE_PATH_RECEIPT_SCHEMA, NATIVE_SHARD_RECEIPT_SCHEMA)


def validate_module_source_paths(value: object) -> dict[str, str]:
    """Validate portable receipt paths, independent of a source checkout."""
    if not isinstance(value, dict) or not value:
        raise _blocked("module source path map must be a nonempty object")
    result: dict[str, str] = {}
    used: set[str] = set()
    for module, raw in value.items():
        if not isinstance(module, str) or not module or not isinstance(raw, str) or not raw:
            raise _blocked("invalid module source path entry")
        path = PurePosixPath(raw)
        suffix = PurePosixPath(lean_module_source_path(module))
        if (
            path.is_absolute() or suffix.is_absolute()
            or ".." in path.parts or ".." in suffix.parts
            or raw != path.as_posix()
            or any(c in raw for c in "\x00\r\n\\")
            or path.parts[-len(suffix.parts):] != suffix.parts
            or raw in used
        ):
            raise _blocked("invalid or repeated module source path")
        used.add(raw)
        result[module] = raw
    return result

def resolve_lake_module_paths(
    source_root: Path, modules: tuple[str, ...],
) -> dict[str, str]:
    """Obtain exact source paths from Lake, restricted to tracked regular files."""
    root = source_root.resolve()
    try:
        tracked = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "--stage", "-z", "--", "."],
        ).decode("utf-8")
        tracked_paths: set[str] = set()
        for row in tracked.split("\0"):
            if not row:
                continue
            metadata, path = row.split("\t", 1)
            mode, _, stage = metadata.split()
            if mode in {"100644", "100755"} and stage == "0" and path.endswith(".lean"):
                tracked_paths.add(path)
        result: dict[str, str] = {}
        for start in range(0, len(modules), 128):
            batch = modules[start:start + 128]
            output = subprocess.check_output(
                ["lake", "query", "--json", *(f"+{m}:lean" for m in batch)],
                cwd=root, text=True, timeout=120,
            )
            result.update(read_lake_module_paths(
                output, modules=batch, source_root=root, tracked_paths=tracked_paths,
            ))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise _blocked(f"native Lake module path query failed: {type(exc).__name__}") from exc
    if len(result) != len(modules):
        raise _blocked("native Lake module path inventory mismatch")
    return validate_module_source_paths(result)
