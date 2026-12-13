"""Versioned nonsecret deployment contract for the existing GCE-backed Preview.

Planning and GCE verification are read-only. No upload, alias assignment,
secret management or production promotion.
"""
import argparse
import json
import re
import subprocess
from pathlib import Path

PROJECT = {
    "projectId": "prj_kga4gqAjmoGLE2FCDjnVAvLzHqro",
    "orgId": "team_3sFOXp5V5U43gViffB3RIeiu",
    "projectName": "theseus-repo-search-preview",
}
SELECTORS = {
    "REPO_SEARCH_CLIENT_AUTH": "oauth",
    "REPO_SEARCH_OAUTH_ISSUER": "https://theseus-repo-search-mcp-semyon-s-nakama.vercel.app",
    "REPO_SEARCH_OAUTH_LOGIN_ORIGIN": "https://theseus-repo-search-login-semyon-s-nakama.vercel.app",
    "REPO_SEARCH_LEXICAL_BACKEND": "postgres",
    "REPO_SEARCH_POSTGRES_PROFILE": "gce-https",
    "REPO_SEARCH_GRAPH_BACKEND": "layerbase",
}
VERCEL = "/home/exedev/.local/bin/vercel"
SERVICE = "theseus-repo-reserve-reader.service"
RELEASES = "/opt/theseus-repo-reserve/releases/"


def check_revision(revision: str) -> None:
    if re.fullmatch(r"[a-f0-9]{40}", revision) is None:
        raise ValueError("exact commit required")


def read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        raise ValueError("missing or invalid staged configuration") from exc


def preview_command(stage: Path, revision: str) -> list[str]:
    check_revision(revision)
    project = read_json(stage / ".vercel/project.json")
    if not isinstance(project, dict) or any(project.get(k) != v for k, v in PROJECT.items()):
        raise ValueError("existing Preview project link required")
    try:
        staged_revision = (stage / "journal/revision.txt").read_text().strip()
    except OSError as exc:
        raise ValueError("staged journal revision missing") from exc
    if staged_revision != revision:
        raise ValueError("staged revision mismatch")
    for name in ("app.py", "canary/accepted-corpora.json", "canary/gce_catalog_routes.json"):
        if not (stage / name).is_file():
            raise ValueError("incomplete prepared Preview package")
    expected = {"framework": "python", "regions": ["fra1"],
                "functions": {"app.py": {"maxDuration": 60,
                              "includeFiles": "{bundle,bin,src,scripts,canary,journal,graphs}/**"}}}
    if read_json(stage / "vercel.json") != expected:
        raise ValueError("Preview runtime envelope mismatch")
    if (stage / "graphs").exists():
        raise ValueError("live profile uses remote Layerbase graphs")
    args = [VERCEL, "deploy", "--environment", "preview", "--scope", "semyon-s-nakama",
            "--project", PROJECT["projectId"], "--yes", "--no-wait",
            "--meta", "gitCommitSha=" + revision]
    for key, value in SELECTORS.items():
        args.extend(("--env", key + "=" + value))
    return args


def verify_gce_paths(revision: str, entrypoint: str, pythonpath: str, envfile: str) -> None:
    check_revision(revision)
    code = RELEASES + revision + "/code"
    if entrypoint != code + "/research/stateless-serving/reserve_api.py":
        raise ValueError("GCE entrypoint revision mismatch")
    paths = pythonpath.split(":")
    if paths[:3] != [code, code + "/src", code + "/research/stateless-serving"]:
        raise ValueError("GCE import revision mismatch")
    if any(p.startswith(RELEASES) and "/code" in p for p in paths[3:]):
        raise ValueError("additional GCE release code path")
    if envfile != "/etc/theseus-repo-reserve/catalog-reader-" + revision[:7] + ".env":
        raise ValueError("GCE environment-file revision mismatch")


def service_state() -> str:
    return subprocess.check_output(
        ["systemctl", "show", SERVICE, "-p", "MainPID", "-p", "ActiveState",
         "-p", "SubState", "-p", "EnvironmentFiles"], text=True)


def verify_live_gce(revision: str) -> dict[str, str | int]:
    check_revision(revision)
    state = service_state()
    values = dict(line.split("=", 1) for line in state.splitlines() if "=" in line)
    if values.get("ActiveState") != "active" or values.get("SubState") != "running":
        raise ValueError("GCE reader not running")
    pid = int(values.get("MainPID", "0"))
    if pid <= 0:
        raise ValueError("GCE reader PID missing")
    envfiles = [line.removeprefix("EnvironmentFiles=").removesuffix(" (ignore_errors=no)")
                for line in state.splitlines() if line.startswith("EnvironmentFiles=")]
    expected = "/etc/theseus-repo-reserve/catalog-reader-" + revision[:7] + ".env"
    if envfiles != ["/etc/theseus-repo-reserve/reader.env", expected]:
        raise ValueError("GCE environment files mismatch")
    proc = Path("/proc") / str(pid)
    entries = [p.decode() for p in (proc / "cmdline").read_bytes().split(b"\0")
               if p.endswith(b"/reserve_api.py")]
    # Only the required nonsecret path is interpreted; never print process environment.
    paths = [p[len(b"PYTHONPATH="):].decode() for p in (proc / "environ").read_bytes().split(b"\0")
             if p.startswith(b"PYTHONPATH=")]
    if len(entries) != 1 or len(paths) != 1:
        raise ValueError("GCE runtime identity incomplete")
    verify_gce_paths(revision, entries[0], paths[0], envfiles[1])
    if service_state() != state:
        raise ValueError("GCE service changed during verification")
    return {"status": "PATHS_VERIFIED", "revision": revision, "pid": pid}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    preview = sub.add_parser("preview")
    preview.add_argument("--stage", type=Path, required=True)
    preview.add_argument("--revision", required=True)
    plan = sub.add_parser("gce-plan")
    plan.add_argument("--revision", required=True)
    plan.add_argument("--entrypoint", required=True)
    plan.add_argument("--pythonpath", required=True)
    plan.add_argument("--environment-file", required=True)
    gce = sub.add_parser("gce")
    gce.add_argument("--revision", required=True)
    args = parser.parse_args()
    if args.operation == "gce-plan":
        verify_gce_paths(args.revision, args.entrypoint, args.pythonpath, args.environment_file)
        print(json.dumps({"status": "PLAN_PATHS_VERIFIED", "revision": args.revision}))
        return
    if args.operation == "gce":
        print(json.dumps(verify_live_gce(args.revision)))
        return
    stage = args.stage.resolve()
    command = preview_command(stage, args.revision)
    print(json.dumps({"status": "PLAN_ONLY", "cwd": str(stage), "argv": command}))


if __name__ == "__main__":
    main()
