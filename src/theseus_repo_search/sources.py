"""Lexical Lean source chunking with provenance; this module is not a Lean parser."""

from __future__ import annotations

import os
import re
import stat
import subprocess
from collections import Counter
from dataclasses import replace
from hashlib import sha256
from pathlib import Path, PurePosixPath

from .errors import RepoSearchError
from .json_contract import strict_json_loads
from .model import Edge, Node, SourceChunk

# Match only a complete modifier followed by a supported declaration kind.
_ATTRIBUTES = r"^\s*(?:@\[[^\[\]\n]*\]\s+)*"
_OLD_MODIFIERS = r"(?:protected\s+|private\s+|noncomputable\s+|unsafe\s+)*"
_DECL_PREFIX = _ATTRIBUTES + r"(?:public\s+|protected\s+|private\s+|noncomputable\s+|unsafe\s+)*"
_DECL_KIND = r"(?:theorem|lemma|def|abbrev|structure|class|inductive|instance)\s+"
_DECL_NAME = r"(?P<name>[^\W\d][\w']*(?:\.[^\W\d][\w']*)*)"
DECL_RE = re.compile(_DECL_PREFIX + _DECL_KIND + _DECL_NAME)
DECL_HEADER_ONLY_RE = re.compile(_DECL_PREFIX + r"(?:theorem|lemma)\s*$")

# Historical source-reference v1 recovery only. Never used for new intake.
_PRE_PUBLIC_DECL_RE = re.compile(_ATTRIBUTES + _OLD_MODIFIERS + _DECL_KIND + _DECL_NAME)
_PRE_PUBLIC_HEADER_RE = re.compile(_ATTRIBUTES + _OLD_MODIFIERS + r"(?:theorem|lemma)\s*$")
_LEGACY_DECL_RE = re.compile(r"^\s*" + _OLD_MODIFIERS + _DECL_KIND + _DECL_NAME)
_LEGACY_HEADER_RE = re.compile(r"^\s*" + _OLD_MODIFIERS + r"(?:theorem|lemma)\s*$")

_RAW_STRING_START = re.compile(r"(?<![\w'])r(#+)?\"" )


# Lean character literals are single lexical tokens. An apostrophe in an
# identifier is not a character opener. Recognize ordinary and escaped chars.
_CHAR_LITERAL = re.compile(r"(?<![\w'])(?:'[^'\\\r\n]'|'\\(?:[xuU][0-9A-Fa-f]+|[^\r\n])')")


_INTERPOLATED_START = re.compile(r"(?<![\w'])(?:s|m|f)!\x22")


def _blank(text: str) -> str:
    return "".join("\n" if ch == "\n" else " " for ch in text)


def _scan_lines(lines: list[str], *, comment_only: bool = False) -> tuple[list[str], list[bool]]:
    """Mask non-code payloads and derive comment boundaries in one pass.

    Interpolation expressions may nest literals and braces. Their content is
    not top-level declaration evidence. This is a lexical subset, not a parser.
    """
    rendered: list[str] = []
    flags: list[bool] = []
    # Frames are (mode, delimiter); braces are nested expression frames.
    stack: list[tuple[str, str]] = []
    escaped = False
    for line in lines:
        out: list[str] = []
        starts_comment = bool(stack and all(mode == "comment" for mode, _ in stack))
        code_seen = bool(stack) and not starts_comment
        first_comment = False
        i = 0

        while i < len(line):
            ch = line[i]
            mode, delimiter = stack[-1] if stack else ("code", "")
            if mode == "comment":
                if line.startswith("/-", i):
                    stack.append(("comment", "-/"))
                    out.extend(_blank(line[i:i+(2)]))
                    i += 2
                elif line.startswith("-/", i):
                    stack.pop()
                    out.extend(_blank(line[i:i+(2)]))
                    i += 2
                else:
                    out.extend(_blank(line[i:i+(1)]))
                    i += 1
                continue
            if mode in ("raw", "identifier"):
                if line.startswith(delimiter, i):
                    stack.pop()
                    if not stack:
                        out.extend(delimiter)
                    else:
                        out.extend(_blank(line[i:i+len(delimiter)]))
                    i += len(delimiter)
                else:
                    out.extend(_blank(line[i:i+(1)]))
                    i += 1
                continue
            if mode in ("string", "interpolated"):
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    stack.pop()
                    if not stack:
                        out.append(ch)
                        i += 1
                        continue
                elif mode == "interpolated" and ch == "{":
                    if line.startswith("{{", i):
                        out.extend(_blank(line[i:i+(2)]))
                        i += 2
                        continue
                    stack.append(("expression", "}"))
                out.extend(_blank(line[i:i+(1)]))
                i += 1
                continue

            visible = not stack
            if line.startswith("--", i):
                if visible and not code_seen:
                    first_comment = True
                out.extend(_blank(line[i:]))
                break
            if line.startswith("/-", i):
                if visible and not code_seen:
                    first_comment = True
                stack.append(("comment", "-/"))
                out.extend(_blank(line[i:i+(2)]))
                i += 2
                continue
            if not ch.isspace():
                code_seen = True
            literal = _CHAR_LITERAL.match(line, i) if ch == "'" else None
            if literal:
                n = literal.end()-i
                if visible:
                    out.extend("'" + " "*(n-2) + "'")
                else:
                    out.extend(_blank(line[i:i+(n)]))
                i += n
                continue
            raw = _RAW_STRING_START.match(line, i) if ch == "r" else None
            interpolated = _INTERPOLATED_START.match(line, i)
            if raw or interpolated:
                token = raw or interpolated
                assert token is not None
                if raw:
                    stack.append(("raw", '"' + (raw.group(1) or "")))
                else:
                    stack.append(("interpolated", '"'))
                n = token.end()-i
                if visible:
                    out.extend(token.group(0))
                else:
                    out.extend(_blank(line[i:i+(n)]))
                i += n
                continue
            if ch in ('"', "«"):
                stack.append(("string", '"') if ch == '"' else ("identifier", "»"))
            elif mode == "expression":
                if ch == "{":
                    stack.append(("expression", "}"))
                elif ch == "}":
                    stack.pop()
            if visible:
                out.append(ch)
            else:
                out.extend(_blank(line[i:i+(1)]))
            i += 1
        rendered.append("".join(out))
        flags.append((starts_comment or first_comment) and (not comment_only or not code_seen))
    return rendered, flags


def _comment_lines(lines: list[str]) -> list[bool]:
    return _scan_lines(lines)[1]


def _code_lines(lines: list[str]) -> list[str]:
    return _mask_syntax_quotations(_scan_lines(lines)[0])


def _mask_syntax_quotations(lines: list[str]) -> list[str]:
    """Do not interpret a quoted command as an actual Lean command.

    Input already has literal payloads and comments masked. This handles
    parenthesized quotations, not macro expansion or arbitrary Lean syntax.
    """
    result: list[str] = []
    depth = 0
    for line in lines:
        out: list[str] = []
        index = 0
        while index < len(line):
            char = line[index]
            if depth:
                if char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
                out.append(char if depth == 0 or char == "\n" else " ")
            elif line.startswith(chr(96) + "(", index):
                depth = 1
                out.extend(line[index:index + 2])
                index += 2
                continue
            else:
                out.append(char)
            index += 1
        result.append("".join(out))
    return result


def _chunk_starts(
    lines: list[str], declaration_lines: list[int], *, legacy_source_reference: bool = False,
) -> list[int]:
    comment_flags = (_comment_lines(lines) if legacy_source_reference
                     else _scan_lines(lines, comment_only=True)[1])
    declaration_set = set() if legacy_source_reference else set(declaration_lines)
    starts: list[int] = []
    for declaration_index in declaration_lines:
        start = declaration_index
        cursor = declaration_index - 1
        while cursor >= 0 and cursor not in declaration_set and (not lines[cursor].strip() or comment_flags[cursor]):
            start = cursor
            cursor -= 1
        starts.append(start)
    return starts




def tracked_lean_files(
    source_root: Path, *, exclude_prefixes: tuple[str, ...] = ()
) -> list[Path]:
    try:
        repo_root_text = subprocess.check_output(
            ["git", "-C", str(source_root), "rev-parse", "--show-toplevel"],
            text=True,
        ).strip()
        repo_root = Path(repo_root_text).resolve()
        relative_root = source_root.resolve().relative_to(repo_root)
        pathspec = "." if relative_root == Path(".") else relative_root.as_posix()
        output = subprocess.check_output(
            ["git", "-C", str(repo_root), "ls-files", "-z", "--", pathspec],
        )
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        raise RuntimeError(f"cannot enumerate tracked source files: {source_root}") from exc

    files: list[Path] = []
    for raw in output.split(b"\0"):
        if not raw:
            continue
        relative = Path(raw.decode("utf-8"))
        path = (repo_root / relative).resolve()
        if path.suffix != ".lean":
            continue
        try:
            relative_to_source = path.relative_to(source_root.resolve())
        except ValueError:
            continue
        relative_posix = relative_to_source.as_posix()
        if any(relative_posix.startswith(prefix) for prefix in exclude_prefixes):
            continue
        files.append(path)
    return sorted(files, key=lambda path: path.relative_to(source_root).as_posix())

# Qualify colliding hints and relative dotted declarations in supported scopes.
# Unique undotted hints retain the existing artifact contract.
_SCOPE_NAME = r"[^\W\d][\w']*(?:\.[^\W\d][\w']*)*"
_SCOPE_COMMAND = re.compile(
    rf"^\s*(?:@\[[^\]\n]*\]\s+)?(?:(?:public|noncomputable)\s+)*"
    rf"(?P<kind>namespace|section|mutual|end)(?:\s+(?P<name>{_SCOPE_NAME}))?\s*$"
)
_SCOPE_PREFIX = re.compile(
    r"^\s*(?:@\[[^\]\n]*\]\s+)?(?:(?:public|private|noncomputable|meta)\s+)*"
    r"(?:namespace|section|mutual|end)\b"
)


def _qualify_collisions(
    code_lines: list[str], declarations: list[tuple[int, str]]
) -> list[tuple[int, str]]:
    counts = Counter(name for _, name in declarations)
    if all(count == 1 and "." not in name for name, count in counts.items()):
        return declarations
    names = dict(declarations)
    scopes: list[tuple[str, str]] = []
    result: list[tuple[int, str]] = []
    for index, line in enumerate(code_lines):
        if _SCOPE_PREFIX.match(line):
            command = _SCOPE_COMMAND.fullmatch(line.rstrip())
            if command is None:
                # Earlier unique dotted declarations have independent scope
                # evidence. Later unsupported syntax cannot change that prefix.
                # Repeated hints still require a complete scan to disambiguate.
                qualified = dict(result)
                processed = Counter(names[i] for i in qualified)
                return [
                    (i, qualified[i] if processed[n] == counts[n] else n)
                    for i, n in declarations
                ]
            kind, name = command.group("kind", "name")
            if kind == "namespace":
                if not name or name.split(".", 1)[0] == "_root_":
                    return declarations
                scopes.extend((kind, part) for part in name.split("."))
            elif kind == "section":
                scopes.extend((kind, part) for part in (name or "").split("."))
            elif kind == "mutual":
                if name:
                    return declarations
                scopes.append((kind, ""))
            elif not scopes:
                return declarations
            elif name:
                suffix = name.split(".")
                if [part for _, part in scopes[-len(suffix):]] != suffix:
                    return declarations
                del scopes[-len(suffix):]
            else:
                scopes.pop()
        if index not in names:
            continue
        name = names[index]
        if (counts[name] > 1 or "." in name) and name.split(".", 1)[0] != "_root_":
            prefix = ".".join(value for kind, value in scopes if kind == "namespace")
            if prefix:
                name = f"{prefix}.{name}"
        result.append((index, name))
    return result


def _chunks_from_text(
    relative_path: str,
    text: str,
    *,
    source_revision: str,
    legacy_source_reference: bool = False,
    pre_public_source_reference: bool = False,
) -> list[SourceChunk]:
    lines = text.splitlines(keepends=True)
    code_lines = _code_lines(lines)
    if legacy_source_reference:
        decl_re, header_re = _LEGACY_DECL_RE, _LEGACY_HEADER_RE
    elif pre_public_source_reference:
        decl_re, header_re = _PRE_PUBLIC_DECL_RE, _PRE_PUBLIC_HEADER_RE
    else:
        decl_re, header_re = DECL_RE, DECL_HEADER_ONLY_RE
    declarations: list[tuple[int, str]] = []
    for index, line in enumerate(code_lines):
        match = decl_re.match(line)
        if not match and header_re.fullmatch(line):
            # A declaration name can follow its keyword on an indented line.
            # Skip only blank/comment lines; never cross another command.
            cursor = index + 1
            while cursor < len(code_lines) and not code_lines[cursor].strip():
                cursor += 1
            if cursor < len(code_lines):
                continuation = code_lines[cursor]
                if (
                    continuation[0].isspace()
                    and not decl_re.match(continuation)
                    and not header_re.fullmatch(continuation)
                ):
                    match = decl_re.match(line + continuation)
        if match:
            declarations.append((index, match.group("name")))
    if not declarations:
        return []

    declarations = _qualify_collisions(code_lines, declarations)
    declaration_lines = [index for index, _ in declarations]
    starts = _chunk_starts(lines, declaration_lines, legacy_source_reference=legacy_source_reference)
    chunks: list[SourceChunk] = []
    for position, ((_, declaration_name), start) in enumerate(zip(declarations, starts, strict=True)):
        end = starts[position + 1] - 1 if position + 1 < len(starts) else len(lines) - 1
        chunk_text = "".join(lines[start : end + 1])
        start_line = start + 1
        end_line = end + 1
        chunks.append(
            SourceChunk(
                id=f"src:{relative_path}:{start_line}:{end_line}",
                source_commit=source_revision,
                source_path=relative_path,
                source_start_line=start_line,
                source_end_line=end_line,
                declaration_hint=declaration_name,
                text=chunk_text,
                content_sha256=sha256(chunk_text.encode()).hexdigest(),
            )
        )
    return chunks


def _source_mismatch(message: str) -> RepoSearchError:
    return RepoSearchError("BLOCKED_SOURCE_MISMATCH", message)


def _read_stable_regular_bytes(target: Path, source_path: str) -> bytes:
    try:
        before = target.lstat()
    except OSError as exc:
        raise _source_mismatch(f"authoritative archive source missing: {source_path}") from exc
    if not stat.S_ISREG(before.st_mode):
        raise _source_mismatch(f"authoritative archive source type changed: {source_path}")
    try:
        with target.open("rb") as fh:
            opened = os.fstat(fh.fileno())
            if (
                not stat.S_ISREG(opened.st_mode)
                or opened.st_dev != before.st_dev
                or opened.st_ino != before.st_ino
            ):
                raise _source_mismatch(
                    f"authoritative archive source changed while opening: {source_path}"
                )
            return fh.read()
    except RepoSearchError:
        raise
    except OSError as exc:
        raise _source_mismatch(f"cannot read authoritative archive source: {source_path}") from exc


def scan_manifest_backed_lean_sources(
    source_root: Path,
    *,
    source_revision: str,
    member_manifest_path: Path,
    expected_manifest_sha256: str | None = None,
    exclude_prefixes: tuple[str, ...] = (),
) -> list[SourceChunk]:
    source_root = source_root.resolve()
    try:
        manifest_bytes = member_manifest_path.read_bytes()
        if (
            expected_manifest_sha256 is not None
            and sha256(manifest_bytes).hexdigest() != expected_manifest_sha256
        ):
            raise _source_mismatch(
                "archive member manifest changed before source consumption"
            )
        manifest = strict_json_loads(manifest_bytes.decode("utf-8"))
    except RepoSearchError:
        raise
    except (OSError, UnicodeError, ValueError) as exc:
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            f"invalid archive member manifest: {exc}",
        ) from exc
    if not isinstance(manifest, dict):
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            "archive member manifest root must be an object",
        )
    if manifest.get("schema") != "theseus.archive-member-manifest.v1":
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            "unsupported archive member manifest schema",
        )
    source = manifest.get("source")
    if not isinstance(source, dict) or source.get("kind") != "archive":
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            "archive member manifest source must be explicit archive authority",
        )
    if source.get("sha256") != source_revision:
        raise _source_mismatch("archive member manifest revision does not match source revision")
    members = manifest.get("members")
    if not isinstance(members, list):
        raise RepoSearchError(
            "BLOCKED_SOURCE_BINDING",
            "archive member manifest members must be an array",
        )

    chunks: list[SourceChunk] = []
    seen_source_paths: set[str] = set()
    for item in members:
        if not isinstance(item, dict) or set(item) != {"path", "source_path", "sha256"}:
            raise RepoSearchError(
                "BLOCKED_SOURCE_BINDING",
                "archive member manifest entry has invalid fields",
            )
        source_path = item.get("source_path")
        expected_sha256 = item.get("sha256")
        if source_path is None:
            continue
        if not isinstance(source_path, str) or not source_path:
            raise RepoSearchError(
                "BLOCKED_SOURCE_BINDING",
                "archive member manifest source_path must be a string or null",
            )
        relative = PurePosixPath(source_path)
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or relative.as_posix() != source_path
        ):
            raise RepoSearchError(
                "BLOCKED_SOURCE_BINDING",
                f"unsafe archive member source_path: {source_path}",
            )
        if source_path in seen_source_paths:
            raise RepoSearchError(
                "BLOCKED_SOURCE_BINDING",
                f"duplicate archive member source_path: {source_path}",
            )
        seen_source_paths.add(source_path)
        if not source_path.endswith(".lean"):
            continue
        if any(source_path.startswith(prefix) for prefix in exclude_prefixes):
            continue
        if (
            not isinstance(expected_sha256, str)
            or len(expected_sha256) != 64
            or any(ch not in "0123456789abcdef" for ch in expected_sha256)
        ):
            raise RepoSearchError(
                "BLOCKED_SOURCE_BINDING",
                f"invalid archive member hash for {source_path}",
            )
        target = source_root.joinpath(*relative.parts)
        data = _read_stable_regular_bytes(target, source_path)
        if sha256(data).hexdigest() != expected_sha256:
            raise _source_mismatch(f"authoritative archive source hash mismatch: {source_path}")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RepoSearchError(
                "BLOCKED_SOURCE_BINDING",
                f"authoritative Lean source is not UTF-8: {source_path}",
            ) from exc
        chunks.extend(
            _chunks_from_text(
                source_path,
                text,
                source_revision=source_revision,
            )
        )

    return sorted(
        chunks,
        key=lambda chunk: (chunk.source_path, chunk.source_start_line, chunk.id),
    )


def scan_lean_sources(
    source_root: Path, *, source_commit: str, tracked_only: bool = False,
    exclude_prefixes: tuple[str, ...] = (), legacy_source_reference: bool = False,
    pre_public_source_reference: bool = False,
) -> list[SourceChunk]:
    source_root = source_root.resolve()
    chunks: list[SourceChunk] = []
    if tracked_only:
        files = tracked_lean_files(source_root, exclude_prefixes=exclude_prefixes)
    else:
        files = sorted(
            (
                path
                for path in source_root.rglob("*.lean")
                if ".lake" not in path.relative_to(source_root).parts
                and not any(path.relative_to(source_root).as_posix().startswith(prefix) for prefix in exclude_prefixes)
            ),
            key=lambda path: path.relative_to(source_root).as_posix(),
        )

    for path in files:
        relative_path = path.relative_to(source_root).as_posix()
        text = path.read_text(encoding="utf-8")
        chunks.extend(
            _chunks_from_text(
                relative_path,
                text,
                source_revision=source_commit, legacy_source_reference=legacy_source_reference,
                pre_public_source_reference=pre_public_source_reference,
            )
        )

    return sorted(chunks, key=lambda chunk: (chunk.source_path, chunk.source_start_line, chunk.id))


def _full_name_matches_hint(full_name: str, hint: str) -> bool:
    return full_name == hint or full_name.endswith(f".{hint}")


def _chunk_declares_member(chunk: SourceChunk, name: str) -> bool:
    return re.search(rf"(?m)^[ \t]*{re.escape(name)}[ \t]*:", chunk.text) is not None


def _disambiguate_owned_hint(
    node: Node, matches: list[SourceChunk], module_names: set[tuple[str, str]]
) -> list[SourceChunk]:
    """Use an exact hint only when competing hints are owned by distinct nodes.

    A short hint alone is not proof of a root declaration. Without an observed
    competing graph node or when hints repeat, retain the old ambiguity.
    """
    if len(matches) <= 1:
        return matches
    exact = [c for c in matches if c.declaration_hint == node.full_name]
    hints = {c.declaration_hint for c in matches}
    if len(exact) != 1 or len(hints) != len(matches):
        return matches
    if all(hint is not None and (node.module, hint) in module_names for hint in hints):
        return exact
    return matches


def bind_manifest_backed_node_sources(
    nodes: list[Node], sources: list[SourceChunk]
) -> list[Node]:
    by_path: dict[str, list[SourceChunk]] = {}
    for chunk in sources:
        if chunk.declaration_hint is None:
            continue
        by_path.setdefault(chunk.source_path, []).append(chunk)

    module_names = {(node.module, node.full_name) for node in nodes}
    bound: list[Node] = []
    for node in nodes:
        expected_path = lean_module_source_path(node.module)
        candidates = by_path.get(expected_path, [])
        if not candidates:
            raise _source_mismatch(
                "archive node belongs to a module with no manifest-backed source chunks: "
                f"{node.full_name} -> {expected_path}"
            )

        matches = [
            chunk
            for chunk in candidates
            if chunk.declaration_hint is not None
            and _full_name_matches_hint(node.full_name, chunk.declaration_hint)
        ]
        matches = _disambiguate_owned_hint(node, matches, module_names)
        if len(matches) > 1:
            raise _source_mismatch(
                "archive node is ambiguously backed by authoritative source chunks: "
                f"{node.full_name} -> {expected_path}"
            )

        if not matches and "." in node.full_name:
            parent_name = node.full_name.rsplit(".", 1)[0]
            matches = [
                chunk
                for chunk in candidates
                if chunk.declaration_hint is not None
                and _full_name_matches_hint(parent_name, chunk.declaration_hint)
                and _chunk_declares_member(chunk, node.name)
            ]
            if len(matches) > 1:
                raise _source_mismatch(
                    "archive node member is ambiguously backed by authoritative source chunks: "
                    f"{node.full_name} -> {expected_path}"
                )

        if not matches:
            # The module itself is manifest-backed, but this declaration has no lexical
            # source evidence. Compiler-generated helpers must not inherit archive authority.
            continue

        chunk = matches[0]
        if chunk.source_revision != node.source_revision:
            raise _source_mismatch(
                f"archive node/source revision mismatch: {node.full_name}"
            )
        bound.append(
            replace(
                node,
                source_path=chunk.source_path,
                source_start_line=chunk.source_start_line,
                source_end_line=chunk.source_end_line,
            )
        )
    return bound


def filter_manifest_backed_edges(
    edges: list[Edge], bound_nodes: list[Node]
) -> list[Edge]:
    node_ids = {node.id for node in bound_nodes}
    return [
        edge
        for edge in edges
        if edge.source_id in node_ids and edge.target_id in node_ids
    ]


def lean_module_source_path(module: str) -> str:
    """Map Lean's escaped component display name to its filesystem path."""
    parts: list[str] = []
    quoted = False
    for char in module:
        if char == "«":
            if quoted:
                raise RepoSearchError("BLOCKED_ARTIFACT_INTEGRITY", "nested quoted Lean module component")
            quoted = True
        elif char == "»":
            if not quoted:
                raise RepoSearchError("BLOCKED_ARTIFACT_INTEGRITY", "unbalanced quoted Lean module component")
            quoted = False
        elif char == "." and not quoted:
            parts.append("/")
        else:
            parts.append(char)
    if quoted:
        raise RepoSearchError("BLOCKED_ARTIFACT_INTEGRITY", "unbalanced quoted Lean module component")
    return "".join(parts) + ".lean"


def bind_node_sources(
    nodes: list[Node], sources: list[SourceChunk], *,
    module_source_paths: dict[str, str] | None = None,
) -> list[Node]:
    by_path_and_name: dict[tuple[str, str], list[SourceChunk]] = {}
    for chunk in sources:
        if chunk.declaration_hint is None:
            continue
        by_path_and_name.setdefault(
            (chunk.source_path, chunk.declaration_hint), []
        ).append(chunk)

    module_names = {(node.module, node.full_name) for node in nodes}
    bound: list[Node] = []
    for node in nodes:
        if node.source_path is not None:
            bound.append(node)
            continue
        expected_path = (
            lean_module_source_path(node.module) if module_source_paths is None
            else module_source_paths[node.module]
        )
        hints = {node.name, node.full_name}
        matches = [chunk for hint in sorted(hints)
                   for chunk in by_path_and_name.get((expected_path, hint), [])]
        matches = _disambiguate_owned_hint(node, matches, module_names)
        if len(matches) != 1:
            bound.append(node)
            continue
        chunk = matches[0]
        bound.append(
            replace(
                node,
                source_path=chunk.source_path,
                source_start_line=chunk.source_start_line,
                source_end_line=chunk.source_end_line,
            )
        )
    return bound
