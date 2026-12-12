"""Check changed catalog entries against immutable evidence and live witness receipts."""
from __future__ import annotations

import argparse
import json
import math
import re
import runpy
import subprocess
import tempfile
from dataclasses import asdict
from hashlib import sha256
from math import ceil
from pathlib import Path

from scripts.consume_accepted_release import verify_and_extract_release
from theseus_repo_search.accepted_catalog import (
    accepted_catalog_sha256,
    load_accepted_catalog,
)
from theseus_repo_search.artifact import artifact_identity, load_artifact
from theseus_repo_search.corpus_coverage import (
    coverage_report,
    validate_live_witness,
    witness_root_budget,
)
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.pg_generation import TABLES, build_manifest, generation_id
from theseus_repo_search.projection import build_projection
from theseus_repo_search.shard_routes import parse_published_routes
from theseus_repo_search.split_intake import motherduck_targets
from theseus_repo_search.split_projection import PROFILE as SPLIT_PROFILE
from theseus_repo_search.split_projection import build_split_projection
from theseus_repo_search.split_turso import split_database_name, split_projection_sha256

SCHEMA = "theseus.corpus-selection-coverage.v1"
POSTGRES_SCHEMA = "theseus.corpus-selection-coverage.v2"
GCE_ROUTES = Path("research/stateless-serving/gce_catalog_routes.json")
LEAN_PREFIX = "lean:"
CATALOG = Path("producer/accepted-corpora.json")
PROFILE = Path.home() / ".local/bin/repo-search"


def read_json(path):
    return strict_json_loads(path.read_text(encoding="utf-8"))


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode()).hexdigest()


def changed_corpora(base, candidate):
    if base.release_repository != candidate.release_repository:
        raise ValueError("release repository change requires separate authority review")
    old = {x.source_id: x for x in base.corpora}
    return [x for x in candidate.corpora if old.get(x.source_id) != x]


def run_json(args):
    return strict_json_loads(subprocess.check_output(args, text=True))


def validate_context(context, witness, item, *, postgres=False):
    root = LEAN_PREFIX + witness["declaration"]
    if (context.get("source_id") != item.source_id
            or context.get("artifact_identity") != item.artifact_identity
            or context.get("status") not in ("FOUND", "DEGRADED")
            or context.get("target_id") != root
            or not any(x.get("declaration_id") == root
                       and x.get("source_path") == witness["source_path"]
                       for x in context.get("chunks", []))):
        raise ValueError("live context did not recover expected source")
    if item.split_projection_sha256 is not None and (
        context.get("graph_backend") not in (("local-duckdb", "layerbase") if postgres else ("local-duckdb",))
        or context.get("split_projection_sha256") != item.split_projection_sha256
    ):
        raise ValueError("live context did not use the selected local split graph")
    if postgres and context.get("lexical_backend") != "postgres":
        raise ValueError("live context did not use PostgreSQL")
    budget = witness_root_budget(witness)
    if budget is not None:
        chunks = context["chunks"]
        tokens = context.get("estimated_tokens")
        if (context.get("status") != "FOUND"
                or context.get("complete_within_scope") is not True
                or any(context.get(k) != [] for k in ("graph_edges", "missing_source", "omitted_chunks"))
                or len(chunks) != 1 or chunks[0].get("distance") != 0
                or type(tokens) is not int or not 0 < tokens <= budget
                or not re.fullmatch(r"[0-9a-f]{64}", str(chunks[0].get("content_sha256", "")))):
            raise ValueError("extended root context must contain one complete bound source")


def validate_extended_root_source(context, witness, nodes, sources, revision):
    if witness_root_budget(witness) is None:
        return
    root = LEAN_PREFIX + witness["declaration"]
    chunk = context["chunks"][0]
    node = next(n for n in nodes if n.id == root)
    location = (node.source_path, node.source_start_line, node.source_end_line)
    validate_source_revision(chunk, revision)
    if (chunk.get("source_path"), chunk.get("source_start_line"), chunk.get("source_end_line")) != location:
        raise ValueError("extended root source range mismatch")
    matches = [s for s in sources
               if (s.source_path, s.source_start_line, s.source_end_line) == location
               and s.source_commit == revision]
    if (len(matches) != 1 or chunk.get("content_sha256") != matches[0].content_sha256
            or context.get("estimated_tokens") != ceil(len(matches[0].text) / 4)):
        raise ValueError("extended root source content mismatch")


def normalize_split_evidence(evidence):
    """Accept the successful intake output without persisting runtime-local paths."""
    if not isinstance(evidence, dict):
        raise TypeError("invalid split evidence")
    if "local" in evidence:
        if evidence.get("status") != "READY" or "split" in evidence:
            raise ValueError("intake not ready or ambiguous split evidence")
        try:
            return {"split": evidence["local"]["split"], "search": evidence["search"], "graph": evidence["graph"]}
        except (KeyError, TypeError) as exc:
            raise ValueError("invalid intake receipt") from exc
    return evidence


def validate_split_evidence(evidence, item, report):
    if item.split_projection_sha256 is None:
        if evidence is not None:
            raise ValueError("unexpected split evidence for full projection")
        return
    if evidence is None:
        raise ValueError("missing split projection evidence")
    if not isinstance(evidence, dict):
        raise TypeError("invalid split projection evidence")
    split = evidence.get("split", {})
    search = evidence.get("search", {})
    graph = evidence.get("graph", {})
    try:
        tables = graph["tables"]
        database = tables[0].split(".", 1)[0]
        valid = (
            split["profile"] == SPLIT_PROFILE
            and split["artifact_identity"] == item.artifact_identity
            and split_projection_sha256(split) == item.split_projection_sha256
            and (split["nodes"], split["edges"]) == (report["graph_nodes"], report["graph_edges"])
            and search["status"] in ("CREATED", "REUSED")
            and search["database"] == split_database_name(item)
            and isinstance(search["database_id"], str) and bool(search["database_id"].strip())
            and search["artifact_identity"] == item.artifact_identity
            and search["split_projection_sha256"] == item.split_projection_sha256
            and graph["status"] in ("CREATED", "REUSED")
            and tables == list(motherduck_targets(item, database))
            and (graph["nodes"], graph["edges"]) == (report["graph_nodes"], report["graph_edges"])
        )
    except (KeyError, IndexError, AttributeError, TypeError, ValueError) as exc:
        raise ValueError("invalid split projection evidence") from exc
    if not valid:
        raise ValueError("split projection identity or target evidence mismatch")


def validate_generation_manifest(manifest, item):
    if (not isinstance(manifest, dict)
            or set(manifest) != {"profile", "source_id", "artifact_identity", "split_pin", "layout_sha256", "files"}
            or manifest["profile"] != "repo-search-postings-generation-v1"
            or manifest["source_id"] != item.source_id
            or manifest["artifact_identity"] != item.artifact_identity
            or manifest["split_pin"] != item.split_projection_sha256
            or not re.fullmatch(r"[a-f0-9]{64}", str(manifest["layout_sha256"]))):
        raise ValueError("PostgreSQL manifest identity mismatch")
    files = manifest["files"]
    if not isinstance(files, dict) or set(files) != {name + ".csv" for name in TABLES}:
        raise ValueError("PostgreSQL manifest file inventory mismatch")
    for entry in files.values():
        if (not isinstance(entry, dict) or set(entry) != {"sha256", "bytes"}
                or not re.fullmatch(r"[a-f0-9]{64}", str(entry["sha256"]))
                or type(entry["bytes"]) is not int or entry["bytes"] < 0):
            raise ValueError("PostgreSQL manifest file receipt mismatch")
    return generation_id(manifest)


def validate_postgres_search(search, item, split, route):
    identity = validate_generation_manifest(search["manifest"], item)
    if (search["status"] != "VERIFIED" or search["backend"] != "postgres"
            or search["generation_id"] != identity
            or search["readback_profile"] != "ordered-local-copy-v1"
            or route is None or any(route.get(k) != v for k, v in {
                "source_id": item.source_id, "artifact_identity": item.artifact_identity,
                "split_pin": item.split_projection_sha256, "generation_id": identity,
                "shard_id": "shard-01"}.items())):
        raise ValueError("PostgreSQL generation or selected route mismatch")
    rows, controls = search["rows"], search["search"]
    if (set(rows) != set(TABLES) or any(type(v) is not int or v < 0 for v in rows.values())
            or rows["nodes"] != split["nodes"] or rows["sources"] != split["sources"]
            or rows["lengths"] != rows["sources"] or rows["meta"] <= 0):
        raise ValueError("PostgreSQL readback count mismatch")
    error = controls["max_abs_error"]
    if (type(controls["controls"]) is not int or controls["controls"] <= 0
            or type(error) not in (int, float) or not math.isfinite(error) or error < 0):
        raise ValueError("PostgreSQL scorer receipt mismatch")
    return identity


def validate_postgres_split_evidence(evidence, item, report, route):
    if not isinstance(evidence, dict) or item.split_projection_sha256 is None:
        raise ValueError("missing PostgreSQL split evidence")
    try:
        split, search, graph = (evidence[k] for k in ("split", "search", "graph"))
        counts = (report["graph_nodes"], report["graph_edges"])
        if (split["profile"] != SPLIT_PROFILE or split["artifact_identity"] != item.artifact_identity
                or split_projection_sha256(split) != item.split_projection_sha256
                or (split["nodes"], split["edges"]) != counts):
            raise ValueError("PostgreSQL split pin mismatch")
        # Same compact table identity as the historical graph store, different provider.
        tables = [name.rsplit(".", 1)[-1] for name in motherduck_targets(item, "repo_search_graphs")]
        if (graph["status"] != "VERIFIED" or graph["backend"] != "layerbase"
                or graph["parity"] != "PASS" or graph["tables"] != tables
                or graph["artifact_identity"] != item.artifact_identity
                or graph["split_projection_sha256"] != item.split_projection_sha256
                or (graph["nodes"], graph["edges"]) != counts):
            raise ValueError("Layerbase projection identity or parity mismatch")
        return validate_postgres_search(search, item, split, route)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("invalid PostgreSQL split evidence") from exc


def selected_gce_route(catalog, item, document):
    rows = document["routes"]
    routes = parse_published_routes(catalog, {
        "schema": "theseus.repo-search.published-routes.v1",
        "routes": [{k: v for k, v in row.items() if k != "authority"} for row in rows]})
    if (document["schema"] != "theseus.repo-search.gce-catalog-routes.v1"
            or set(routes) != {c.source_id for c in catalog.corpora}):
        raise ValueError("GCE route inventory differs from candidate catalog")
    return next(row for row in rows if row["source_id"] == item.source_id)


def verify_postgres_manifest(item, split, root, expected):
    # Reuse the canonical exporter, without requiring the database driver in CI.
    code = Path(__file__).resolve().parents[1] / "research/postgres-postings"
    export = runpy.run_path(str(code / "export.py"))["_export_verified"]
    compact = runpy.run_path(str(code / "shard_plan.py"))["compact_layout"](item)
    suffix = "-compact" if compact else ""
    layout = sha256((code / f"schema{suffix}.sql").read_bytes() + b"\0" +
                    (code / f"finish{suffix}.sql").read_bytes()).hexdigest()
    stage = root / "pg-stage"
    export(item, root / "split", stage, split)
    actual = build_manifest(stage, source_id=item.source_id, artifact_identity=item.artifact_identity,
                            split_pin=item.split_projection_sha256, layout_sha256=layout)
    if actual != expected:
        raise ValueError("PostgreSQL manifest differs from independently reconstructed stage")


def verify_split_pin(item, artifact_path, *, postgres_manifest=None):
    if item.split_projection_sha256 is None:
        return
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        full = root / "full.sqlite"
        fingerprint = build_projection(artifact_path, full)
        split = build_split_projection(full, root / "split", fingerprint)
        if split_projection_sha256(split) != item.split_projection_sha256:
            raise ValueError("split pin differs from independently reconstructed accepted artifact")
        if postgres_manifest is not None:
            verify_postgres_manifest(item, split, root, postgres_manifest)



def bind_extended_source_digest(context):
    for chunk in context.get("chunks", []):
        if not isinstance(chunk.get("text"), str):
            raise TypeError("extended root source text missing")
        chunk["content_sha256"] = sha256(chunk["text"].encode()).hexdigest()


def capture_witness(catalog_path, item, w, profile, *, postgres=False, runner=None):
    run = runner or run_json
    root = LEAN_PREFIX + w["declaration"]
    args = [str(profile), "query", "--catalog", str(catalog_path.resolve())]
    result = run([*args, "graph-search", root, "--source", item.source_id,
                       "--limit", "1", "--mode", "evidence", "--depth", "1",
                       "--graph-limit", "50", *(["--reverse"] if w["direction"] == "reverse" else [])])
    graph = result["graphs"][0] if result.get("graphs") else {}
    validate_live_witness(result, w, item.source_id, item.artifact_identity,
                          graph.get("projection_nodes"), graph.get("projection_edges"),
                          expected_backend="postgres+kusto" if postgres else "turso+kusto")
    budget = witness_root_budget(w)
    context = run([*args, "context", item.source_id, root,
                        "--depth", "0" if budget is not None else "1",
                        "--max-edges", "50", "--token-budget", str(budget or 4000)])
    if budget is not None:
        bind_extended_source_digest(context)
    validate_context(context, w, item, postgres=postgres)
    # Retain identifiers and observed topology, not full source text.
    for hit in result["hits"]:
        hit.pop("text", None)
    for chunk in context["chunks"]:
        chunk.pop("text", None)
    return {"graph_search": result, "context": context}


def capture_live(catalog_path, item, plan, *, split_evidence=None, profile=PROFILE, schema=SCHEMA, runner=None):
    catalog = load_accepted_catalog(catalog_path)
    if schema not in (SCHEMA, POSTGRES_SCHEMA):
        raise ValueError("unsupported coverage receipt schema")
    receipt = {"schema": schema, "source_id": item.source_id,
               "artifact_identity": item.artifact_identity,
               "fingerprint_sha256": item.fingerprint_sha256,
               "catalog_sha256": accepted_catalog_sha256(catalog),
               "plan_sha256": digest(plan), "plan": plan, "witnesses": []}
    if item.split_projection_sha256 is not None:
        if split_evidence is None:
            raise ValueError("split projection evidence required")
        receipt["split_evidence"] = normalize_split_evidence(split_evidence)
    elif split_evidence is not None:
        raise ValueError("unexpected split evidence")
    for w in plan["witnesses"]:
        receipt["witnesses"].append(capture_witness(catalog_path, item, w, profile, postgres=schema == POSTGRES_SCHEMA, runner=runner))
    return receipt


def validate_receipt(receipt, item, catalog, report, *, route=None):
    schema = receipt.get("schema")
    if schema not in (SCHEMA, POSTGRES_SCHEMA):
        raise ValueError("unsupported coverage receipt schema")
    postgres = schema == POSTGRES_SCHEMA
    expected = {"schema": schema, "source_id": item.source_id,
                "artifact_identity": item.artifact_identity,
                "fingerprint_sha256": item.fingerprint_sha256,
                "catalog_sha256": accepted_catalog_sha256(catalog),
                "plan_sha256": digest(receipt["plan"])}
    if any(receipt.get(k) != v for k, v in expected.items()):
        raise ValueError("coverage receipt identity or plan mismatch")
    identity = None
    if postgres:
        identity = validate_postgres_split_evidence(receipt.get("split_evidence"), item, report, route)
    else:
        validate_split_evidence(receipt.get("split_evidence"), item, report)
    witnesses = receipt["plan"]["witnesses"]
    if len(receipt["witnesses"]) != len(witnesses):
        raise ValueError("coverage receipt missing live witnesses")
    for w, captured in zip(witnesses, receipt["witnesses"], strict=True):
        result = captured["graph_search"]
        context = captured["context"]
        if any(x.get("catalog_sha256") != expected["catalog_sha256"] for x in (result, context)):
            raise ValueError("live witness catalog mismatch")
        if postgres and any(x.get("generation_id") != identity for x in (result, context)):
            raise ValueError("live PostgreSQL generation mismatch")
        validate_live_witness(result, w, item.source_id, item.artifact_identity,
                              report["graph_nodes"], report["graph_edges"],
                              expected_backend="postgres+kusto" if postgres else "turso+kusto")
        validate_context(context, w, item, postgres=postgres)


def validate_source_revision(row, expected):
    observed = [row[key] for key in ("source_revision", "source_commit") if key in row]
    if not observed or any(value != expected for value in observed):
        raise ValueError("live witness source revision mismatch")


def verify_selection(item, catalog, receipt, artifact_path, *, route=None):
    manifest, nodes, edges, sources = load_artifact(artifact_path)
    if artifact_identity(manifest) != item.artifact_identity:
        raise ValueError("selection artifact identity mismatch")
    if receipt.get("schema") == POSTGRES_SCHEMA:
        authority = manifest.source_authority
        if route is None or route.get("authority") != {"kind": authority.kind, **asdict(authority)}:
            raise ValueError("GCE route source authority differs from immutable artifact")
    raw = read_json(artifact_path / "raw-depgraph.json")
    report = coverage_report(raw, nodes, edges, sources, receipt["plan"], manifest.producer.kind)
    validate_receipt(receipt, item, catalog, report, route=route)
    postgres_manifest = receipt['split_evidence']['search']['manifest'] if receipt['schema'] == POSTGRES_SCHEMA else None
    verify_split_pin(item, artifact_path, postgres_manifest=postgres_manifest)
    for witness, captured in zip(receipt["plan"]["witnesses"], receipt["witnesses"], strict=True):
        result, context = captured["graph_search"], captured["context"]
        validate_extended_root_source(context, witness, nodes, sources, manifest.source_revision)
        graph = result["graphs"][0]
        hit = result["hits"][0]
        for row in (graph, hit, context):
            validate_source_revision(row, manifest.source_revision)
        if graph.get("producer_kind") != manifest.producer.kind:
            raise ValueError("live witness producer kind mismatch")
    return report


def validate_release_tag(item):
    match = re.fullmatch(r"accepted-artifact/[A-Za-z0-9_-]+/([0-9a-f]{16,64})", item.release_tag)
    if match is None or not item.artifact_identity.startswith(match.group(1)):
        raise ValueError("unsafe or mismatched release identity prefix")


def check_pr(base_sha):
    if not re.fullmatch(r"[0-9a-f]{40}", base_sha):
        raise ValueError("base must be an exact commit")
    candidate = load_accepted_catalog(CATALOG)
    with tempfile.TemporaryDirectory() as tmp:
        base_path = Path(tmp) / "base.json"
        base_path.write_bytes(subprocess.check_output(["git", "show", f"{base_sha}:{CATALOG}"]))
        base = load_accepted_catalog(base_path)
        selected = changed_corpora(base, candidate)
        # An unchanged catalog row cannot silently point at new producer inputs.
        changed_ids = {item.source_id for item in selected}
        for item in candidate.corpora:
            if item.source_id in changed_ids:
                continue
            for pin in (item.source_descriptor, item.runner_config or "producer/runner.json"):
                original = subprocess.check_output(["git","show",f"{base_sha}:{pin}"])
                if original != Path(pin).read_bytes():
                    raise ValueError(f"selected producer pin changed without replacement: {item.source_id}: {pin}")
        # Resolve every required receipt before network or heavy work.
        for item in selected:
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", item.source_id):
                raise ValueError("unsafe source id")
            if not (Path("producer/coverage") / (item.source_id+".json")).is_file():
                raise ValueError(f"missing corpus coverage receipt: {item.source_id}")
        for item in selected:
            receipt = read_json(Path("producer/coverage") / (item.source_id+".json"))
            if receipt.get("schema") != POSTGRES_SCHEMA:
                raise ValueError("new GCE selection requires v2 coverage receipt")
            route = selected_gce_route(candidate, item, read_json(GCE_ROUTES))
            validate_release_tag(item)
            for asset in (item.package_asset, item.receipt_asset):
                if not re.fullmatch(r"[A-Za-z0-9_.-]+", asset) or asset in (".",".."):
                    raise ValueError("unsafe release asset basename")
            with tempfile.TemporaryDirectory() as work_dir:
                work = Path(work_dir)
                repo = ["--repo", candidate.release_repository]
                subprocess.run(["gh","release","verify",item.release_tag,*repo], check=True)
                subprocess.run(["gh","release","download",item.release_tag,*repo,
                                "--pattern",item.package_asset,"--pattern",item.receipt_asset,
                                "--dir",str(work)], check=True)
                for asset in (item.package_asset,item.receipt_asset):
                    subprocess.run(["gh","release","verify-asset",item.release_tag,str(work/asset),*repo], check=True)
                tag = run_json(["gh","api",f"repos/{candidate.release_repository}/git/ref/tags/{item.release_tag}"])
                if tag["object"]["sha"] != read_json(work/item.receipt_asset)["acceptance"]["repository_head"]:
                    raise ValueError("immutable release tag/acceptance mismatch")
                verified = verify_and_extract_release(
                    archive=work/item.package_asset, receipt=work/item.receipt_asset,
                    source_descriptor=Path(item.source_descriptor),
                    runner_config=Path(item.runner_config or "producer/runner.json"),
                    dest=work/"verified")
                if (verified["artifact_identity"],verified["fingerprint_sha256"]) != (item.artifact_identity,item.fingerprint_sha256):
                    raise ValueError("catalog fingerprint mismatch")
                report = verify_selection(item,candidate,receipt,work/"verified/artifact",route=route)
                compact = {key: value for key,value in report.items()
                           if key not in {"lexical_only_paths", "excluded_raw_modules", "excluded_raw_declarations"}}
                compact["lexical_only_path_count"] = len(report["lexical_only_paths"])
                compact["coverage_report_sha256"] = digest(report)
                print(json.dumps({"source_id":item.source_id,**compact},sort_keys=True),flush=True)
    print(f"CORPUS_SELECTION_COVERAGE_PASS changed={len(selected)}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command",required=True)
    c = sub.add_parser("check-pr")
    c.add_argument("--base",required=True)
    r = sub.add_parser("record-live")
    r.add_argument("--catalog",type=Path,default=CATALOG)
    r.add_argument("--source-id",required=True)
    r.add_argument("--plan",type=Path,required=True)
    r.add_argument("--out",type=Path,required=True)
    r.add_argument("--split-evidence",type=Path)
    r.add_argument("--profile",type=Path,default=PROFILE)
    r.add_argument("--postgres",action="store_true",help="record explicit v2 PostgreSQL candidate observations")
    args = p.parse_args()
    if args.command == "check-pr":
        check_pr(args.base)
    else:
        catalog = load_accepted_catalog(args.catalog)
        item = next(x for x in catalog.corpora if x.source_id == args.source_id)
        receipt = capture_live(args.catalog,item,read_json(args.plan),
                               split_evidence=read_json(args.split_evidence) if args.split_evidence else None,
                               profile=args.profile.resolve(), schema=POSTGRES_SCHEMA if args.postgres else SCHEMA)
        if args.postgres:
            route = selected_gce_route(catalog, item, read_json(GCE_ROUTES))
            split = receipt["split_evidence"]["split"]
            validate_receipt(receipt, item, catalog, {"graph_nodes": split["nodes"], "graph_edges": split["edges"]}, route=route)
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(json.dumps(receipt,ensure_ascii=False,sort_keys=True,indent=2)+"\n")
        print("LIVE_CORPUS_WITNESSES_CAPTURED",item.source_id)

if __name__ == "__main__":
    main()
