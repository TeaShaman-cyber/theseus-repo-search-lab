"""Stage and compose separately built private Vercel heartbeat output."""
import json
import shutil
from pathlib import Path

SCHEDULE = {"poincare-heartbeat": {"schedule": "*/15 * * * *", "function": "api/heartbeat"}}
TRIGGER = [{"type": "schedule/v1beta"}]
FUNCTION = Path("functions/api/heartbeat.func")


def checked_path(path: Path) -> Path:
    """Reject traversal and symlink components before any file operation."""
    absolute = path.absolute()
    if absolute != path.resolve(strict=True):
        raise ValueError("noncanonical or symlink path")
    return absolute


def checked_tree(path: Path) -> None:
    checked_path(path)
    if any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in path.rglob("*")):
        raise ValueError("nonregular or symlink tree")


def prepare(stage: Path) -> None:
    stage = checked_path(stage)
    if not (stage / "journal").is_dir():
        raise ValueError("heartbeat requires existing journal/OTLP runtime")
    for name in ("src", "scripts", "canary", "journal"):
        checked_tree(stage / name)
    for name in ("requirements.txt", ".python-version", "canary/heartbeat_entry.py"):
        checked_path(stage / name)
    target = stage.with_name(stage.name + "-heartbeat")
    if target.exists() or target.is_symlink():
        raise ValueError("heartbeat staging destination already exists")
    target.mkdir()
    for name in ("src", "scripts", "canary", "journal"):
        shutil.copytree(stage / name, target / name,
                        ignore=shutil.ignore_patterns("__pycache__", ".env*", ".vercel", ".git"))
    for name in ("requirements.txt", ".python-version"):
        shutil.copyfile(stage / name, target / name)
    (target / "api").mkdir()
    shutil.copyfile(stage / "canary/heartbeat_entry.py", target / "api/heartbeat.py")
    config = {"framework": None, "regions": ["fra1"], "schedules": SCHEDULE,
              "functions": {"api/heartbeat.py": {
                  "maxDuration": 30, "includeFiles": "{src,scripts,canary,journal}/**",
                  "experimentalTriggers": TRIGGER}}}
    (target / "vercel.json").write_text(json.dumps(config) + "\n")


def compose(stage: Path) -> None:
    """Only import the standalone function; never import private build routes/static."""
    stage = checked_path(stage)
    main = checked_path(stage / ".vercel/output")
    private = checked_path(stage.with_name(stage.name + "-heartbeat") / ".vercel/output")
    config_path = checked_path(main / "config.json")
    checked_path(private / "config.json")
    checked_path(main / "functions")
    api = main / "functions/api"
    if api.exists() or api.is_symlink():
        checked_path(api)
    checked_tree(private / FUNCTION)
    config = json.loads(config_path.read_text())
    candidate = json.loads((private / "config.json").read_text())
    func = private / FUNCTION
    spec = json.loads((func / ".vc-config.json").read_text())
    if (config.get("version") != 3 or candidate.get("version") != 3
            or config.get("schedules") not in (None, {})
            or candidate.get("schedules") != SCHEDULE
            or not (main / "functions/python.func").is_dir()
            or (main / FUNCTION).exists()
            or spec.get("runtime") != "python3.12"
            or spec.get("handler") != "vc__handler__python.vc_handler"
            or spec.get("experimentalTriggers") != TRIGGER
            or spec.get("filePathMap")
            or func.is_symlink() or any(p.is_symlink() for p in func.rglob("*"))
            or not all((func / name).is_file() for name in (
                "api/heartbeat.py", "canary/heartbeat.py", "scripts/__init__.py",
                "src/theseus_repo_search/turso_group_reader.py", "vc__handler__python.py",
                "_vendor/vercel_runtime/vc_init.py"))):
        raise ValueError("invalid or conflicting private standalone build output")
    shutil.copytree(func, main / FUNCTION)
    config["schedules"] = SCHEDULE
    config_path.write_text(json.dumps(config, indent=2) + "\n")


if __name__ == "__main__":
    # The operator runs this from the already staged MCP build directory.
    # No CLI-supplied source or destination paths are accepted.
    import sys
    if len(sys.argv) != 1:
        raise SystemExit("run from the staged MCP build directory without arguments")
    compose(Path.cwd())
