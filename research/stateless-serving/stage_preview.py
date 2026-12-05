"""Stage the previously verified portable runtime for a protected preview.

This prepares files only. It never authenticates, deploys or changes a project.
"""
import argparse
import json
import shutil
import subprocess
from pathlib import Path

from runtime_identity import verify_prepared_code


def journal_driver_requirements(requirements: str) -> str:
    chunks: list[str] = []
    for line in requirements.splitlines(keepends=True):
        if line and not line.startswith((" ", "#", "\n")):
            chunks.append(line)
        elif chunks:
            chunks[-1] += line
    return "".join(chunk for chunk in chunks if chunk.startswith(
        ("psycopg==", "psycopg[binary]==", "psycopg-binary==", "certifi==")
    ))


def stage_journal(root: Path, out: Path, revision: str) -> None:
    target = out / "journal"
    target.mkdir()
    for name in ("postgres_journal.py", "runtime_journal.py"):
        shutil.copyfile(root / "research/portable-journal" / name, target / name)
    for name in ("adapter.py", "server.py", "stage_bridge.py", "compact_trace.py", "otlp_export.py"):
        shutil.copyfile(root / "gateway" / name, target / name)
    (target / "revision.txt").write_text(revision + "\n")
    # Use the exact independently locked driver wheels; shared typing_extensions
    # is already pinned in the gateway lock. Export with hashes intact.
    requirements = subprocess.check_output(["uv","export","--project",
        str(root / "research/portable-journal"),"--locked","--format",
        "requirements-txt","--no-dev","--no-emit-project","--no-header"],text=True)
    with (out / "requirements.txt").open("a") as stream:
        stream.write(journal_driver_requirements(requirements))


def stage_heartbeat(out: Path) -> None:
    if not (out / "journal").is_dir():
        raise ValueError("heartbeat requires the existing journal/OTLP runtime")
    (out / "jobs").mkdir()
    shutil.copyfile(out / "canary/heartbeat_entry.py", out / "jobs/heartbeat.py")


def preview_config(heartbeat: bool) -> dict:
    functions: dict[str, dict[str, object]] = {
        "app.py": {"maxDuration": 30, "includeFiles": "{bundle,bin,src,scripts,canary,journal,graphs}/**"},
    }
    config: dict[str, object] = {
        "framework": "python",
        "functions": functions,
        "regions": ["fra1"],
    }
    if heartbeat:
        functions["jobs/heartbeat.py"] = {
            "maxDuration": 30,
            "includeFiles": "{src,scripts,canary,journal}/**",
            "experimentalTriggers": [{"type": "schedule/v1beta"}],
        }
        config["schedules"] = {"poincare-heartbeat": {
            "schedule": "*/15 * * * *", "entrypoint": "jobs/heartbeat.py"
        }}
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--journal", action="store_true")
    parser.add_argument("--graphs-cache", type=Path)
    parser.add_argument("--heartbeat", action="store_true")
    args = parser.parse_args()
    if args.heartbeat and not args.journal:
        parser.error("--heartbeat requires --journal")
    root = Path(__file__).resolve().parents[2]
    prepared = args.prepared.resolve()
    receipt = json.loads((prepared / "receipt.json").read_text())
    if receipt["status"] != "PASS" or receipt["exact_parity"] != 6 or not receipt["restart_parity"]:
        raise ValueError("portable verification required")
    revision = verify_prepared_code(root, prepared / "runtime", receipt.get("code_identity"))
    out = args.out.resolve()
    out.mkdir()
    for name in ("src", "scripts", "canary", "bundle", "bin"):
        shutil.copytree(prepared / "runtime" / name, out / name,
                        ignore=shutil.ignore_patterns("__pycache__", ".env*", ".vercel", ".git"))
    verify_prepared_code(root, out, receipt.get("code_identity"))
    shutil.copyfile(Path(__file__).with_name("preview_app.py"), out / "app.py")
    shutil.copyfile(root / "gateway/requirements.lock", out / "requirements.txt")
    if args.journal:
        stage_journal(root, out, revision)
    if args.graphs_cache is not None:
        from graph_bundle import pack_graphs

        from theseus_repo_search.accepted_catalog import load_accepted_catalog
        catalog_path = root / "producer/accepted-corpora.json"
        catalog = load_accepted_catalog(catalog_path)
        pack_graphs(catalog,args.graphs_cache.resolve(),out/"graphs")
        shutil.copyfile(catalog_path,out/"graphs/accepted-corpora.json")
    (out / ".python-version").write_text("3.12\n")
    if args.heartbeat:
        stage_heartbeat(out)
    (out / "vercel.json").write_text(json.dumps(preview_config(args.heartbeat), separators=(",", ":")) + "\n")
    print(json.dumps({"status": "STAGED_NOT_DEPLOYED", "files": sum(f.is_file() for f in out.rglob("*")),
                      "bytes": sum(f.stat().st_size for f in out.rglob("*") if f.is_file())}))


if __name__ == "__main__":
    main()
