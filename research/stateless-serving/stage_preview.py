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
    stage_database_driver(root, out)


def stage_database_driver(root: Path, out: Path) -> None:
    # Use the exact independently locked driver wheels; shared typing_extensions
    # is already pinned in the gateway lock. Export with hashes intact.
    requirements = subprocess.check_output(["uv","export","--project",
        str(root / "research/portable-journal"),"--locked","--format",
        "requirements-txt","--no-dev","--no-emit-project","--no-header"],text=True)
    with (out / "requirements.txt").open("a") as stream:
        stream.write(journal_driver_requirements(requirements))



def stage_catalog(root, out, revision):
    from gce_catalog import routes_for
    from runtime_layerbase import load_bundled_catalog

    # Read the catalog from the same immutable Git revision as runtime code.
    path = out / "canary/accepted-corpora.json"
    path.write_bytes(subprocess.check_output(
        ["git", "-C", str(root), "show", f"{revision}:producer/accepted-corpora.json"]))
    routes_for(load_bundled_catalog(path),
               json.loads((out / "canary/gce_catalog_routes.json").read_text()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--journal", action="store_true")
    parser.add_argument("--postgres", action="store_true", help="include locked PostgreSQL reader wheels")
    parser.add_argument("--graphs-cache", type=Path)
    args = parser.parse_args()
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
    stage_catalog(root, out, revision)
    shutil.copyfile(Path(__file__).with_name("preview_app.py"), out / "app.py")
    shutil.copyfile(root / "gateway/requirements.lock", out / "requirements.txt")
    if args.journal:
        stage_journal(root, out, revision)
    elif args.postgres:
        stage_database_driver(root, out)
    if args.graphs_cache is not None:
        from graph_bundle import pack_graphs

        from theseus_repo_search.accepted_catalog import load_accepted_catalog
        catalog_path = root / "producer/accepted-corpora.json"
        catalog = load_accepted_catalog(catalog_path)
        pack_graphs(catalog,args.graphs_cache.resolve(),out/"graphs")
        shutil.copyfile(catalog_path,out/"graphs/accepted-corpora.json")
    (out / ".python-version").write_text("3.12\n")
    (out / "vercel.json").write_text(json.dumps({
        "framework": "python",
        "functions": {"app.py": {"maxDuration": 30, "includeFiles": "{bundle,bin,src,scripts,canary,journal,graphs}/**"}},
        "regions": ["fra1"],
    }, separators=(",", ":")) + "\n")
    print(json.dumps({"status": "STAGED_NOT_DEPLOYED", "files": sum(f.is_file() for f in out.rglob("*")),
                      "bytes": sum(f.stat().st_size for f in out.rglob("*") if f.is_file())}))


if __name__ == "__main__":
    main()
