"""Generate GCE placement metadata from independently verified generation pins."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.shard_routes import parse_published_routes


def build(root: Path, pins):
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    if not isinstance(pins, dict) or set(pins) != {item.source_id for item in catalog.corpora}:
        raise ValueError("generation inventory differs from accepted catalog")
    rows = []
    for item in catalog.corpora:
        descriptor = strict_json_loads((root / item.source_descriptor).read_text())
        if not isinstance(descriptor, dict) or descriptor.get("source_id") != item.source_id:
            raise ValueError("source descriptor identity differs")
        if "source_commit" in descriptor:
            authority = {"kind": "git", "repo": descriptor["source_repo"],
                         "commit": descriptor["source_commit"], "subdir": descriptor["source_subdir"]}
        else:
            authority = {"kind": "archive", "url": descriptor["archive_url"],
                         "sha256": descriptor["archive_sha256"], "format": descriptor["archive_format"],
                         "subdir": descriptor["source_subdir"]}
        rows.append({"source_id": item.source_id, "artifact_identity": item.artifact_identity,
                     "split_pin": item.split_projection_sha256, "generation_id": pins[item.source_id],
                     "shard_id": "shard-01", "authority": authority})
    parse_published_routes(catalog, {"schema": "theseus.repo-search.published-routes.v1",
                                   "routes": [{k: v for k, v in row.items() if k != "authority"}
                                              for row in rows]})
    return {"schema": "theseus.repo-search.gce-catalog-routes.v1", "routes": rows}


def main():
    root = Path(__file__).resolve().parents[1]
    pins = strict_json_loads(sys.stdin.read())
    print(json.dumps(build(root, pins), indent=2))


if __name__ == "__main__":
    main()
