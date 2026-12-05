"""Research-only SQL replay of Nikolaou's pinned public proof graph."""
import argparse
import csv
import hashlib
import itertools
import json
import subprocess
import tempfile
from pathlib import Path

SOURCE_SHA256 = "b04282abee424ba567f8af3433330df5ac79763a5a297550f89c4759a82f4435"
SOURCE_COMMIT = "c8c2fcf8df475c804a4940b0325832962e6f2737"
SQL = Path(__file__).with_name("replay.sql")


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


def flatten(data, root):
    nodes = data["nodes"]
    names = {node["name"]: i for i, node in enumerate(nodes)}
    if len(names) != len(nodes):
        raise ValueError("duplicate exact Lean name")

    def index(value):
        if type(value) is not int or not 0 <= value < len(nodes):
            raise ValueError("invalid node index")
        return value

    proofs = data["proofs"]
    if len({p["const"] for p in proofs}) != len(proofs):
        raise ValueError("duplicate proof identity")
    closures = []
    seeds = []
    for i, proof in enumerate(proofs):
        closure = [index(v) for v in proof["closure"]]
        if not closure or len(closure) != len(set(closure)) or len(closure) != proof["closure_size"]:
            raise ValueError("invalid declared closure")
        closures.append(set(closure))
        seeds.extend((i, names[c["name"]]) for c in proof["consts"])
    write_csv(root / "edges.csv", ("dependent", "dependency"),
              ((i, index(v)) for i, node in enumerate(nodes) for v in node["deps"]))
    write_csv(root / "seeds.csv", ("proof_id", "node_id"), seeds)
    write_csv(root / "closure.csv", ("proof_id", "node_id"),
              ((i, v) for i, closure in enumerate(closures) for v in sorted(closure)))
    return closures


def replay(data):
    with tempfile.TemporaryDirectory(prefix="nikolaou-sql-") as tmp:
        root = Path(tmp)
        expected = flatten(data, root)
        result = subprocess.run(
            ["duckdb", "-batch", "-bail", "-no-init", "-json", ":memory:"],
            input=SQL.read_text(), cwd=root, capture_output=True, text=True, timeout=90, check=False)
        if result.returncode:
            raise RuntimeError(f"DuckDB replay failed ({result.returncode}): {result.stderr[-2000:]}")
        rows = json.loads(result.stdout)
    if len(rows) != 1:
        raise ValueError("unexpected SQL receipt")
    receipt = rows[0]
    pairs = receipt.pop("pairs") or []
    wanted = [{"a": a, "b": b, "intersection": len(expected[a] & expected[b]),
               "union_size": len(expected[a] | expected[b])}
              for a, b in itertools.combinations(range(len(expected)), 2)]
    if (receipt["missing"] or receipt["extra"] or receipt["proofs"] != len(expected)
            or pairs != wanted):
        raise ValueError("SQL closure or pair-count mismatch")
    return {**receipt, "pair_counts_verified": len(pairs)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    args = parser.parse_args()
    raw = args.export.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        raise ValueError("not the pinned released export")
    data = json.loads(raw)
    receipt = replay(data)
    if (len(data["nodes"]), len(data["proofs"]), receipt["edge_entries"],
            receipt["distinct_edges"], receipt["pair_counts_verified"]) != (19291, 22, 446780, 322005, 231):
        raise ValueError("unexpected released inventory")
    print(json.dumps({"schema": "theseus.nikolaou-sql-replay.v1", "status": "PASS",
                      "source": "nnikolaou/Proof-space-similarity", "source_commit": SOURCE_COMMIT,
                      "source_sha256": SOURCE_SHA256, "nodes": len(data["nodes"]),
                      "dependency_semantics": "combined untyped exported dependencies, dependent-to-dependency",
                      "duckdb": subprocess.check_output(["duckdb", "--version"], text=True).strip(),
                      **receipt}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
