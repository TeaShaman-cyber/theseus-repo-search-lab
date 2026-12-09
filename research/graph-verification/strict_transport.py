"""Research verifier: exact bytes, explicit NULL checks and typed schema."""
from __future__ import annotations

import csv
import os
import tempfile

from theseus_repo_search.local_graph_cache import _native

SCHEMA = {
    "compact_edges": ("source_key:BIGINT", "target_key:BIGINT", "relation:VARCHAR",
                      "evidence_grade:VARCHAR", "producer:VARCHAR"),
    "edges": ("source_id:VARCHAR", "target_id:VARCHAR", "relation:VARCHAR",
              "evidence_grade:VARCHAR", "producer:VARCHAR"),
    "nodes": ("node_key:BIGINT", "id:VARCHAR"),
}
SCHEMA_ROWS = [[table, *field.split(":")] for table, fields in SCHEMA.items() for field in fields]
QUERY = """
SELECT table_name,column_name,data_type FROM information_schema.columns
WHERE table_schema='main' AND table_name IN ('nodes','compact_edges','edges')
ORDER BY table_name,ordinal_position;
SELECT count(*) FROM compact_edges;
SELECT node_key,id,(node_key IS NOT NULL AND id IS NOT NULL)
FROM nodes ORDER BY node_key;
SELECT a.node_key,b.node_key,e.relation,e.evidence_grade,e.producer,
(a.node_key IS NOT NULL AND b.node_key IS NOT NULL AND e.relation IS NOT NULL
 AND e.evidence_grade IS NOT NULL AND e.producer IS NOT NULL)
FROM edges e LEFT JOIN nodes a ON encode(a.id)=encode(e.source_id)
LEFT JOIN nodes b ON encode(b.id)=encode(e.target_id)
ORDER BY a.node_key,b.node_key,encode(e.relation),encode(e.producer);
"""
FULL = """
SELECT source_key,target_key,relation,evidence_grade,producer,
(source_key IS NOT NULL AND target_key IS NOT NULL AND relation IS NOT NULL
 AND evidence_grade IS NOT NULL AND producer IS NOT NULL)
FROM compact_edges ORDER BY source_key,target_key,encode(relation),encode(producer);
"""


def expect(actual, row, message):
    if next(actual, None) != row:
        raise ValueError(message)


def verify_strict(root, db, executable, *, full=True):
    """Row equality to independently verified split. Full also checks hidden storage."""
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8", newline="") as result:
        _native(executable, db, QUERY + (FULL if full else ""), read_only=True, output=result)
        nbytes = os.fstat(result.fileno()).st_size
        result.seek(0)
        actual = csv.reader(result)
        for row in SCHEMA_ROWS:
            expect(actual, row, "native graph column schema differs")
        count = next(actual, None)
        with (root / "nodes.csv").open(encoding="utf-8", newline="") as f:
            expected = csv.reader(f)
            next(expected)
            for row in expected:
                expect(actual, [*row, "true"], "native graph node dictionary differs")
        edges = 0
        with (root / "edges.csv").open(encoding="utf-8", newline="") as f:
            expected = csv.reader(f)
            next(expected)
            for row in expected:
                expect(actual, [*row, "true"], "native graph serving view differs")
                edges += 1
        if count != [str(edges)]:
            raise ValueError("native compact edge count differs")
        if full:
            with (root / "edges.csv").open(encoding="utf-8", newline="") as f:
                expected = csv.reader(f)
                next(expected)
                for row in expected:
                    expect(actual, [*row, "true"], "native compact edge rows differ")
        if next(actual, None) is not None:
            raise ValueError("unexpected native graph rows")
        return nbytes
