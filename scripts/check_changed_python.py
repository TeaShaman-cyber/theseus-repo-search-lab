"""Fast changed-file Ruff feedback, matching the existing Heavy Python policy."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

RULES = "I001,B904,B905,PT018,RUF005,SIM105"
DIFF_FILTER = "--diff-filter=ACMRT"
PY312 = ("gateway/", "research/stateless-serving/", "research/portable-journal/", "research/postgres-postings/")


def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(root), *args])


def changed_files(root: Path, base: str) -> list[str]:
    anchor = git(root, "merge-base", "HEAD", base).decode().strip()
    paths: set[bytes] = set()
    for args in (
        ("diff", "--name-only", "-z", DIFF_FILTER, anchor + "...HEAD"),
        ("diff", "--name-only", "-z", DIFF_FILTER),
        ("diff", "--cached", "--name-only", "-z", DIFF_FILTER),
        ("ls-files", "-z", "--others", "--exclude-standard"),
    ):
        paths.update(git(root, *args).split(b"\0"))
    return sorted(path for raw in paths if (path := os.fsdecode(raw)).endswith(".py")
                  and (root / path).is_file() and not (root / path).is_symlink())


def check(root: Path, base: str) -> int:
    files = changed_files(root, base)
    if not files:
        print("CHANGED_RUFF_NO_PYTHON files=0")
        return 0
    executable = shutil.which("ruff")
    if executable is None:
        print("CHANGED_RUFF_UNAVAILABLE missing=ruff", file=sys.stderr)
        return 2
    for target in ("py311", "py312"):
        selected = [p for p in files if (p.startswith(PY312)) == (target == "py312")]
        if not selected:
            continue
        result = subprocess.run(
            [executable, "check", "--isolated", "--target-version", target,
             "--extend-select", RULES, "--", *selected], cwd=root, check=False,
        )
        if result.returncode:
            return result.returncode
    print(f"CHANGED_RUFF_PASS files={len(files)}")
    return 0


def main() -> int:
    try:
        root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").decode().strip())
        return check(root, os.environ.get("THESEUS_DEV_BASE_REF", "origin/main"))
    except subprocess.CalledProcessError:
        print("CHANGED_RUFF_UNAVAILABLE git baseline unavailable", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
