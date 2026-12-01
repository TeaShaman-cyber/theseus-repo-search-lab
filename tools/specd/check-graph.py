"""Native graph and compiled spec smoke, isolated from the checkout."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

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
        symbols = {
            "compose_discovery": "helper_discovery.py",
            "selectable_sources": "helper_corpus.py",
            "reconcile_corpus": "helper_corpus.py",
            "recommend_followup": "helper_routing.py",
            "rank_branches": "helper_graph_ranking.py",
            "assemble_packet": "helper_evidence_packet.py",
            "select_evidence": "helper_evidence_selection.py",
        }
        for symbol, file in symbols.items():
            result = native("graph", "search", symbol, "--symbols", "--limit", "10")
            if not any(row["symbol"]["name"] == symbol and
                       row["symbol"]["filePath"] == "default:src/theseus_repo_search/" + file
                       for row in result["symbols"]):
                raise ValueError(f"missing helper symbol: {symbol}")
        expected_contexts = {
            "default:helper/discovery": {"default:helper/discovery", "default:helper/corpus-awareness"},
            "default:helper/corpus-awareness": {"default:helper/corpus-awareness"},
            "default:helper/evidence-selection": {
                "default:helper/evidence-selection", "default:helper/evidence-packet",
                "default:helper/graph-ranking", "default:helper/corpus-awareness",
            },
            "default:helper/evidence-packet": {
                "default:helper/evidence-packet", "default:helper/graph-ranking", "default:helper/corpus-awareness",
            },
            "default:helper/graph-ranking": {
                "default:helper/graph-ranking", "default:helper/corpus-awareness",
            },
            "default:helper/evidence-routing": {
                "default:helper/evidence-routing", "default:helper/corpus-awareness",
            },
        }
        for root, expected in expected_contexts.items():
            context = native("specs", "context", root, "--follow-deps")
            if context["warnings"] or {row["spec"] for row in context["specs"]} != expected:
                raise ValueError(f"incomplete native spec context: {root}")
        print("SPECD_GRAPH_PASS", stats["fileCount"], stats["symbolCount"], stats["specCount"])


if __name__ == "__main__":
    main()
