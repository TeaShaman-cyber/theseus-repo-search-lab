"""Build the skill-only update from the exact observed App manifest.

Read the private manifest from stdin and write the ZIP to stdout. Only the
canonical adjacent skill is read; no caller-supplied filesystem paths.
"""
import argparse
import io
import json
import re
import sys
import zipfile
from pathlib import Path


def build_overlay(manifest: dict, skill: bytes, version: str) -> bytes:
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
        "skills/repo-search-usage/SKILL.md": skill,
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, body in sorted(files.items()):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, body)
    return output.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    skill = (Path(__file__).parent/"skills/repo-search-usage/SKILL.md").read_bytes()
    sys.stdout.buffer.write(build_overlay(json.load(sys.stdin), skill, args.version))
