"""Require fresh, intact native SpecD archive coverage for runtime Git changes."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "tools/specd/node_modules/.bin/specd"
ARCHIVE = ".specd/archive/"
PREFIXES = ("src/theseus_repo_search/helper_",)
EXACT = set()
HELPER_SPEC = {
    "src/theseus_repo_search/helper_discovery.py": "default:helper/discovery",
    "src/theseus_repo_search/helper_corpus.py": "default:helper/corpus-awareness",
    "src/theseus_repo_search/helper_routing.py": "default:helper/evidence-routing",
    "src/theseus_repo_search/helper_graph_ranking.py": "default:helper/graph-ranking",
    "src/theseus_repo_search/helper_evidence_packet.py": "default:helper/evidence-packet",
    "src/theseus_repo_search/helper_evidence_selection.py": "default:helper/evidence-selection",
}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=30)


def protected(path):
    return path in EXACT or (path.startswith(PREFIXES) and PurePosixPath(path).name not in {"AGENTS.md", "README.md"})


def tree(commit, *paths):
    result = {}
    for entry in git("ls-tree", "-r", "-z", commit, "--", *paths).split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            mode, kind, oid = meta.decode("ascii").split()
            result[os.fsdecode(path)] = (mode, kind, oid)
    return result


def archive_dirs(entries):
    return {path[len(ARCHIVE):].split("/", 1)[0] for path in entries
            if path.startswith(ARCHIVE) and "/" in path[len(ARCHIVE):]}


def materialize(snapshot, entries):
    for name, (mode, kind, oid) in entries.items():
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or kind != "blob" or mode not in {"100644", "100755"}:
            raise ValueError(f"unsafe snapshot entry: {name}")
        target = snapshot / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(git("cat-file", "blob", oid))


def design_paths(text):
    affected = False
    result = set()
    for line in text.splitlines():
        if line.startswith("## "):
            affected = line == "## Affected areas"
        elif affected:
            match = re.match(r"^- `([^`]+)`(?:\s|$)", line)
            if match:
                result.add(match[1])
    return result


def resolve_base(tip, head):
    if not re.fullmatch(r"[0-9a-f]{40}", tip):
        raise ValueError("expected exact Git base SHA")
    return git("merge-base", tip, head).decode().strip()


def verify_existing_preview(preview, head_files, base_files):
    if preview["warnings"]:
        raise ValueError(f"native spec preview warnings: {preview['warnings']}")
    merged = dict(base_files)
    seen = set()
    for row in preview["files"]:
        name = row["filename"]
        if name not in merged or name in seen:
            raise ValueError("unexpected native preview file")
        seen.add(name)
        merged[name] = row["merged"]
    if merged != head_files:
        raise ValueError("native preview differs from committed canonical spec")


@contextmanager
def spec_replay_context(snapshot, archive, scope, base_entries):
    """Reconstruct scoped pre-change specs from exact merge-base bytes."""
    removed = []
    restored = []
    try:
        for spec_id in sorted(scope):
            workspace, relative = spec_id.split(":", 1)
            path = PurePosixPath(relative)
            if workspace != "default" or not relative or path.is_absolute() or ".." in path.parts:
                raise ValueError("unsupported spec scope")
            canonical = "specs/" + relative
            staged = archive / "specs" / workspace / relative
            previous = {name: entry for name, entry in base_entries.items()
                        if name.startswith(canonical + "/")}
            if staged.exists():
                if previous:
                    raise ValueError("new-spec archive targets a pre-existing spec")
                for name in ("spec.md", "verify.md"):
                    if (snapshot / canonical / name).read_bytes() != (staged / name).read_bytes():
                        raise ValueError("new-spec archive differs from canonical spec")
            elif not previous:
                raise ValueError("delta archive has no base spec")
            for file in (snapshot / canonical).iterdir():
                if not file.is_file():
                    raise ValueError("unexpected nested spec artifact")
                removed.append((file, file.read_bytes()))
                file.unlink()
            (snapshot / canonical).rmdir()
            materialize(snapshot, previous)
            restored.extend(snapshot / name for name in previous)
        yield
    finally:
        for file in restored:
            file.unlink()
        for file, content in removed:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)


def main(base):
    head = git("rev-parse", "HEAD").decode().strip()
    base = resolve_base(base, head)
    changed = {os.fsdecode(p) for p in git("diff", "--name-only", "--no-renames", "-z", base, head, "--").split(b"\0") if p}
    required = {path for path in changed if protected(path)}
    if not required:
        print("SpecD diff coverage: no protected runtime paths")
        return

    base_entries = tree(base, ARCHIVE, "specs")
    old = archive_dirs(base_entries)
    old_names = {json.loads(git("cat-file", "blob", entry[2]))["name"]
                 for path, entry in base_entries.items()
                 if path.startswith(ARCHIVE) and path.endswith("/manifest.json")}
    entries = tree(head, "specd.yaml", "specs", ARCHIVE)
    fresh = archive_dirs(entries) - old
    if not fresh:
        raise ValueError("no fresh native archive for: " + ", ".join(sorted(required)))

    # Use exact committed bytes, not an editable working copy. Native status
    # can mutate manifests while detecting drift, so run on disposable data.
    with tempfile.TemporaryDirectory(prefix="rs-specd-diff-") as directory:
        snapshot = Path(directory)
        materialize(snapshot, entries)
        env = dict(os.environ, GIT_CONFIG_COUNT="2",
                   GIT_CONFIG_KEY_0="user.name", GIT_CONFIG_VALUE_0="SpecD QA",
                   GIT_CONFIG_KEY_1="user.email", GIT_CONFIG_VALUE_1="specd-qa@example.invalid")
        subprocess.run(["git", "init", "-q", str(snapshot)], check=True, env=env)

        def native(*args):
            return json.loads(subprocess.check_output(
                [str(CLI), "--config", "specd.yaml", *args, "--format", "json"],
                cwd=snapshot, env=env, text=True, timeout=30))

        specs = {s["path"] for w in native("specs", "list")["workspaces"] for s in w["specs"]}
        covered = set()
        seen_names = set()
        seen_specs = set()
        linked_by_path = {}
        # Preserve links from either exact tree, including removed links.
        for source in (base_entries, entries):
            for lock, entry in source.items():
                if not lock.startswith("specs/") or not lock.endswith("/spec-lock.json"):
                    continue
                if entry[0] not in {"100644", "100755"}:
                    raise ValueError(f"unsafe native spec link: {lock}")
                data = json.loads(git("cat-file", "blob", entry[2]))
                spec_id = "default:" + lock[len("specs/"):-len("/spec-lock.json")]
                for item in data.get("implementation", []):
                    file = item.get("file", "")
                    if file.startswith("default:"):
                        linked_by_path.setdefault(file[len("default:"):], set()).add(spec_id)
        for folder in sorted(fresh):
            archive = snapshot / ARCHIVE / folder
            manifest = json.loads((archive / "manifest.json").read_text())
            name = manifest["name"]
            if name in old_names or name in seen_names:
                raise ValueError(f"reused native change identity: {name}")
            seen_names.add(name)
            shown = native("archives", "show", name)
            scope = set(shown["specIds"])
            if (shown["name"] != name or shown["state"] != "archivable"
                    or not scope or not scope <= specs or scope != set(manifest["specIds"])
                    or any(not spec.startswith("default:helper/") for spec in scope)):
                raise ValueError(f"invalid native archive scope: {folder}")
            active = snapshot / ".specd/changes" / folder
            active.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(archive, active)
            if seen_specs & scope:
                raise ValueError("multiple fresh archives for one spec require separate PRs")
            seen_specs.update(scope)
            existing = {}
            for spec_id in scope:
                _, relative = spec_id.split(":", 1)
                canonical = "specs/" + relative
                if any(path.startswith(canonical + "/") for path in base_entries):
                    existing[spec_id] = {
                        filename: (snapshot / canonical / filename).read_text()
                        for filename in ("spec.md", "verify.md")
                    }
            with spec_replay_context(snapshot, archive, scope, base_entries):
                status = native("changes", "status", name)
                for spec_id, head_files in existing.items():
                    _, relative = spec_id.split(":", 1)
                    base_files = {filename: (snapshot / "specs" / relative / filename).read_text()
                                  for filename in head_files}
                    preview = native("changes", "spec-preview", name, spec_id)
                    verify_existing_preview(preview, head_files, base_files)
            shutil.rmtree(active)
            if (status.get("name") != name or status.get("state") != "archiving"
                    or status.get("blockers") != [] or status.get("review", {}).get("required") is not False
                    or not status.get("artifacts")
                    or any(a.get("effectiveStatus") not in {"complete", "skipped"} for a in status["artifacts"])
                    or not {"proposal", "specs", "verify", "design", "tasks"} <=
                    {a["type"] for a in status["artifacts"] if a.get("effectiveStatus") == "complete"}):
                raise ValueError(f"invalid native archive lifecycle: {name}; {status.get('blockers')}")
            paths = design_paths((archive / "design.md").read_text())
            # Existing native links can constrain an explicit design path.
            # Unlinked files still need a declared canonical spec and review.
            for path in required & paths:
                linked = linked_by_path.get(path, set())
                if path in HELPER_SPEC and HELPER_SPEC[path] not in scope:
                    continue
                if not linked or linked & scope:
                    covered.add(path)
        missing = required - covered
        if missing:
            raise ValueError("no fresh validated design coverage for: " + ", ".join(sorted(missing)))
        print(f"SpecD diff coverage: {len(required)} protected paths covered by fresh native archives")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError("usage: check-diff.py BASE_SHA")
        main(sys.argv[1])
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"SPECD_DIFF_GATE_FAIL: {exc}") from exc
