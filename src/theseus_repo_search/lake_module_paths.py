"""Validate native Lake :lean facet results against tracked project paths."""
from __future__ import annotations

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
