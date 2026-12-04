"""Bind prepared runtime code to the exact clean source revision."""
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

CODE_ROOTS = {"src": "src", "scripts": "scripts", "research/stateless-serving": "canary"}


def _git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def _digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"runtime code must be a regular file: {path.name}")
    return sha256(path.read_bytes()).hexdigest()


def source_identity(root):
    revision = _git(root, "rev-parse", "HEAD").decode().strip()
    if _git(root, "status", "--porcelain", "--untracked-files=no").strip():
        raise ValueError("clean tracked source required")
    names = _git(root, "ls-tree", "-r", "--name-only", "-z", revision, "--", *CODE_ROOTS)
    files = {}
    for name in names.decode().split("\0"):
        if not name:
            continue
        for source, target in CODE_ROOTS.items():
            if name.startswith(source + "/"):
                relative = target + name[len(source):]
                files[relative] = _digest(root / name)
                break
    if not files:
        raise ValueError("empty runtime code inventory")
    return {"revision": revision, "files": files}


def copy_runtime_code(root, runtime, identity):
    for source, target in CODE_ROOTS.items():
        (runtime / target).mkdir()
        for name in identity["files"]:
            if name.startswith(target + "/"):
                destination = runtime / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / source / Path(name).relative_to(target), destination)
    verify_prepared_code(root, runtime, identity)


def _runtime_inventory(runtime):
    observed = {}
    for target in CODE_ROOTS.values():
        directory = runtime / target
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("prepared runtime code inventory missing directory")
        for path in directory.rglob("*"):
            if path.is_symlink():
                raise ValueError("prepared runtime code inventory contains symlink")
            if path.is_file():
                observed[path.relative_to(runtime).as_posix()] = _digest(path)
    return observed


def verify_prepared_code(root, runtime, identity):
    expected = source_identity(root)
    if not isinstance(identity, dict) or identity.get("revision") != expected["revision"]:
        raise ValueError("prepared runtime revision mismatch")
    if identity.get("files") != expected["files"]:
        raise ValueError("prepared receipt code inventory mismatch")
    observed = _runtime_inventory(runtime)
    if observed != expected["files"]:
        raise ValueError("prepared runtime code inventory mismatch")
    return expected["revision"]
