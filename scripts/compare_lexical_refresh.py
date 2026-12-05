"""Compare verified Git artifacts without granting release or selection authority."""
from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

from theseus_repo_search.artifact import artifact_identity, load_artifact
from theseus_repo_search.model import ArtifactManifest, Node


def snapshot(path: Path) -> tuple[ArtifactManifest, list[Node], int]:
    manifest, nodes, _edges, chunks = load_artifact(path)
    if (not isinstance(manifest, ArtifactManifest)
            or not manifest.created_from_authoritative_commit
            or manifest.producer.kind != "lean-dep-viz"
            or manifest.authority_receipt_sha256 is None
            or manifest.sources_sha256 is None):
        raise ValueError("lexical refresh requires authoritative exact Git artifacts with sources")
    return manifest, nodes, len(chunks)


def unbound(node: Node) -> Node:
    return replace(node, source_path=None, source_start_line=None, source_end_line=None)


def compare(baseline: Path, candidate: Path, baseline_identity: str) -> dict[str, object]:
    old, old_nodes, old_chunks = snapshot(baseline)
    if artifact_identity(old) != baseline_identity:
        raise ValueError("baseline identity mismatch")
    new, new_nodes, new_chunks = snapshot(candidate)
    # Both raw graphs are already verified against the authority receipts.
    # Every manifest field except the two lexical member hashes must match.
    if replace(old, nodes_sha256=new.nodes_sha256, sources_sha256=new.sources_sha256) != new:
        raise ValueError("nonlexical manifest changed")
    old_nodes.sort(key=lambda node: node.id)
    new_nodes.sort(key=lambda node: node.id)
    added = moved = old_bound = 0
    for before, after in zip(old_nodes, new_nodes, strict=True):
        if unbound(before) != unbound(after):
            raise ValueError("nonlexical node fields changed")
        if before.source_path is not None:
            old_bound += 1
            if after.source_path is None:
                raise ValueError(f"lost binding: {before.id}")
            moved += before != after
        elif after.source_path is not None:
            added += 1
    candidate_identity = artifact_identity(new)
    return {
        "schema": "theseus.lexical-refresh-parity.v1",
        "status": "UNCHANGED" if baseline_identity == candidate_identity else "PASS",
        "baseline_identity": baseline_identity,
        "candidate_identity": candidate_identity,
        "source_commit": old.source_commit,
        "authority_receipt_sha256": old.authority_receipt_sha256,
        "edges_sha256": old.edges_sha256,
        "nodes": old.nodes_count,
        "edges": old.edges_count,
        "old_sources_sha256": old.sources_sha256,
        "new_sources_sha256": new.sources_sha256,
        "old_chunks": old_chunks,
        "new_chunks": new_chunks,
        "old_bound": old_bound,
        "new_bound": old_bound + added,
        "added_bindings": added,
        "changed_bound_locations": moved,
        "release_authority": "NONE",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--baseline-identity", required=True)
    args = parser.parse_args()
    print(json.dumps(compare(args.baseline, args.candidate, args.baseline_identity), sort_keys=True))


if __name__ == "__main__":
    main()
