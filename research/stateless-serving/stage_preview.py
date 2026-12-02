"""Stage the previously verified portable runtime for a protected preview.

This prepares files only. It never authenticates, deploys or changes a project.
"""
import argparse
import json
import shutil
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    prepared = args.prepared.resolve()
    receipt = json.loads((prepared / "receipt.json").read_text())
    if receipt["status"] != "PASS" or receipt["exact_parity"] != 6 or not receipt["restart_parity"]:
        raise ValueError("portable verification required")
    out = args.out.resolve()
    out.mkdir()
    for name in ("src", "scripts", "canary", "bundle", "bin"):
        shutil.copytree(prepared / "runtime" / name, out / name,
                        ignore=shutil.ignore_patterns("__pycache__", ".env*", ".vercel", ".git"))
    shutil.copyfile(Path(__file__).with_name("preview_app.py"), out / "app.py")
    shutil.copyfile(root / "gateway/requirements.lock", out / "requirements.txt")
    (out / ".python-version").write_text("3.12\n")
    (out / "vercel.json").write_text(json.dumps({
        "framework": "python",
        "functions": {"app.py": {"maxDuration": 30, "includeFiles": "{bundle,bin,src,scripts,canary}/**"}},
        "regions": ["fra1"],
    }, separators=(",", ":")) + "\n")
    print(json.dumps({"status": "STAGED_NOT_DEPLOYED", "files": sum(f.is_file() for f in out.rglob("*")),
                      "bytes": sum(f.stat().st_size for f in out.rglob("*") if f.is_file())}))


if __name__ == "__main__":
    main()
