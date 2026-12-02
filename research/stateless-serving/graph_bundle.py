"""Pack already verified graph projections; read one bounded graph at a time."""
from contextlib import contextmanager
import gzip
import json
from hashlib import sha256
from pathlib import Path
import tempfile

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.split_graph_query import _check_cache, _serving_root

SCHEMA = "theseus.research.graph-bundle.v1"
MAX_GRAPH_BYTES = 16 * 1024 * 1024


def pack_graphs(catalog, cache_root, destination):
    destination.mkdir()
    rows = {}
    for item in catalog.corpora:
        graph = _check_cache(_serving_root(item, cache_root), item)
        if not 0 < graph.stat().st_size <= MAX_GRAPH_BYTES:
            raise ValueError("graph exceeds research bundle size bound")
        data = graph.read_bytes()
        digest = sha256(data).hexdigest()
        name = digest + ".gz"
        (destination / name).write_bytes(gzip.compress(data, compresslevel=6, mtime=0))
        rows[item.source_id] = {"artifact_identity":item.artifact_identity,
                               "split_projection_sha256":item.split_projection_sha256,
                               "sha256":digest,"bytes":len(data)}
    manifest = {"schema":SCHEMA,"catalog_sha256":accepted_catalog_sha256(catalog),"graphs":rows}
    (destination / "manifest.json").write_text(json.dumps(manifest,sort_keys=True)+"\n")
    return manifest


class GraphBundle:
    def __init__(self, catalog, root):
        self.root = root
        try:
            manifest = json.loads((root / "manifest.json").read_text())
            rows = manifest["graphs"]
            if (manifest["schema"] != SCHEMA or manifest["catalog_sha256"] != accepted_catalog_sha256(catalog)
                    or set(rows) != {item.source_id for item in catalog.corpora}):
                raise ValueError("catalog mismatch")
            self._rows = {}
            for item in catalog.corpora:
                row = rows[item.source_id]
                digest = row["sha256"]
                if (row["artifact_identity"] != item.artifact_identity
                        or row["split_projection_sha256"] != item.split_projection_sha256
                        or not isinstance(digest,str) or len(digest)!=64
                        or any(c not in "0123456789abcdef" for c in digest)
                        or type(row["bytes"]) is not int or not 0 < row["bytes"] <= MAX_GRAPH_BYTES):
                    raise ValueError("graph receipt mismatch")
                self._rows[item] = row
        except (OSError,ValueError,TypeError,KeyError) as exc:
            raise RepoSearchError("BLOCKED_LOCAL_GRAPH_INTEGRITY","invalid prepared graph bundle") from exc

    @contextmanager
    def open_graph(self,item):
        row = self._rows.get(item)
        if row is None:
            raise RepoSearchError("UNAVAILABLE_LOCAL_GRAPH","graph not in accepted bundle")
        # No network, recovery, or caller-defined path. Only the selected
        # immutable file is materialized into request-local scratch storage.
        try:
            with gzip.open(self.root/(row["sha256"]+".gz"),"rb") as stream:
                data=stream.read(row["bytes"]+1)
            if len(data)!=row["bytes"] or sha256(data).hexdigest()!=row["sha256"]:
                raise ValueError("graph bytes mismatch")
        except (OSError,EOFError,ValueError) as exc:
            raise RepoSearchError("BLOCKED_LOCAL_GRAPH_INTEGRITY","prepared graph bytes invalid") from exc
        with tempfile.TemporaryDirectory(prefix="rs-prepared-graph-") as tmp:
            path=Path(tmp)/"graph.duckdb"
            path.write_bytes(data)
            yield path
