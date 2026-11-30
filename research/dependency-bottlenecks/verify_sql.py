"""Independent full accepted local graph checks for complete bounded observations."""
import json
import os
import subprocess
from pathlib import Path

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.split_graph_query import ensure_serving_graph


def literal(value):
    return "'" + value.replace("'", "''") + "'"


def distance(db, candidate, target, removed, depth):
    sql = f"""WITH RECURSIVE walk(id,d) AS (
    SELECT {literal(candidate)},0
    UNION
    SELECT e.target_id,w.d+1 FROM walk w JOIN edges e ON e.source_id=w.id
    WHERE w.d<{int(depth)} AND e.relation='value_dependency'
      AND e.evidence_grade='ELABORATED_VALUE_DEPENDENCY'
      AND e.source_id<>{literal(removed)} AND e.target_id<>{literal(removed)}
    ) SELECT coalesce(min(d),-1) FROM walk WHERE id={literal(target)}"""
    return int(subprocess.check_output(
        ["duckdb", "-readonly", "-no-init", "-no-stdin", "-csv", "-noheader", str(db), "-c", sql],
        text=True, timeout=30).strip())


def main():
    catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
    cache = Path(os.environ.get("REPO_SEARCH_GRAPH_CACHE", str(Path.home()/".cache/theseus-repo-search")))
    records = Path("research/dependency-bottlenecks/265-controls.jsonl").read_text().splitlines()
    for record in records:
        row = json.loads(record)
        if not row["complete_within_scope"]:
            continue
        item = next(c for c in catalog.corpora if c.source_id == row["source"])
        assert item.artifact_identity == row["artifact_identity"]
        if not row["intermediates"]:
            continue
        db = ensure_serving_graph(catalog, item, repository_root=Path.cwd(), cache_root=cache)
        for result in row["intermediates"]:
            node = result["node"]
            for candidate in result["witness_candidates"]:
                observed = distance(db, candidate, row["target"], node, row["depth"])
                expected = len(result["bypass_paths"][candidate])-1 if candidate in result["bypass_paths"] else -1
                assert observed == expected, (candidate, node, observed, expected)
                print(json.dumps({"source": row["source"], "artifact_identity": item.artifact_identity,
                                  "target": row["target"], "candidate": candidate, "removed": node,
                                  "depth": row["depth"], "alternate_distance": observed},
                                 sort_keys=True, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
