"""Stage and compose separately built private Vercel heartbeat output."""
import argparse
import json
import shutil
from pathlib import Path

SCHEDULE = {"poincare-heartbeat": {"schedule": "*/15 * * * *", "function": "api/heartbeat"}}
TRIGGER = [{"type": "schedule/v1beta"}]
FUNCTION = Path("functions/api/heartbeat.func")


def prepare(stage: Path, target: Path) -> None:
    if not (stage / "journal").is_dir():
        raise ValueError("heartbeat requires existing journal/OTLP runtime")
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


def compose(main: Path, private: Path) -> None:
    """Only import the standalone function; never import private build routes/static."""
    config_path = main / "config.json"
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "compose"))
    parser.add_argument("main", type=Path)
    parser.add_argument("private", type=Path)
    args = parser.parse_args()
    if args.operation == "prepare":
        prepare(args.main, args.private)
    else:
        compose(args.main, args.private)


if __name__ == "__main__":
    main()
