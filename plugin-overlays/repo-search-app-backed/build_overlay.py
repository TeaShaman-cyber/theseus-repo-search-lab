"""Build the skill-only update from the exact observed App manifest.

The caller supplies the current private manifest outside Git. Never change
the existing App binding, presentation, or MCP configuration.
"""
import argparse
import json
import re
from pathlib import Path
import zipfile


def build_overlay(root: Path, manifest_path: Path, output: Path, version: str) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("apps") != "./.app.json" or not manifest.get("name"):
        raise ValueError("expected existing App-backed manifest")
    if manifest.get("mcpServers") or manifest.get("mcp"):
        raise ValueError("unexpected separate MCP configuration")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("invalid version")
    if tuple(map(int, version.split("."))) <= tuple(map(int, manifest["version"].split("."))):
        raise ValueError("version must increase")
    manifest = {**manifest, "version": version, "skills": "./skills"}
    files = {
        ".codex-plugin/plugin.json": (json.dumps(manifest, ensure_ascii=False, indent=2)+"\n").encode(),
        "skills/repo-search-usage/SKILL.md": (root/"skills/repo-search-usage/SKILL.md").read_bytes(),
    }
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, body in sorted(files.items()):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    build_overlay(Path(__file__).parent, args.manifest, args.output, args.version)
