"""Native graph and compiled spec smoke, isolated from the checkout."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "tools/specd/node_modules/.bin/specd"


def main():
    with tempfile.TemporaryDirectory(prefix="rs-specd-graph-") as directory:
        workspace = Path(directory)
        for name in ("src", "specs", ".specd/metadata"):
            shutil.copytree(ROOT / name, workspace / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(ROOT / "specd.yaml", workspace)
        subprocess.run(["git", "init", "-q"], cwd=workspace, check=True)

        def native(*args):
            return json.loads(subprocess.check_output(
                [str(CLI), "--config", "specd.yaml", *args, "--format", "json"],
                cwd=workspace, text=True, timeout=30))

        specs = [row for ws in native("specs", "list", "--metadata-status")["workspaces"]
                 for row in ws["specs"]]
        if not specs or any(row.get("metadataStatus") != "fresh" for row in specs):
            raise ValueError("native metadata missing or stale")
        indexed = native("graph", "index")
        stats = native("graph", "stats")
        if indexed["errors"] or not stats["symbolCount"] or not stats["specCount"]:
            raise ValueError("incomplete native graph")
        for symbol in ("selectable_sources", "reconcile_corpus"):
            result = native("graph", "search", symbol, "--symbols", "--limit", "10")
            if not any(row["symbol"]["name"] == symbol and
                       row["symbol"]["filePath"] == "default:src/theseus_repo_search/helper_corpus.py"
                       for row in result["symbols"]):
                raise ValueError(f"missing helper symbol: {symbol}")
        context = native("specs", "context", "default:helper/corpus-awareness", "--follow-deps")
        if context["warnings"] or not any(
            row["spec"] == "default:helper/corpus-awareness" for row in context["specs"]
        ):
            raise ValueError("missing native corpus-awareness context")
        print("SPECD_GRAPH_PASS", stats["fileCount"], stats["symbolCount"], stats["specCount"])


if __name__ == "__main__":
    main()
