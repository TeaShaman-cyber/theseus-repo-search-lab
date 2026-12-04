"""Bounded offline split-serving research, NOT a production MCP frontend.

Reuse canonical search and graph operations; no cloud credentials or recovery
at request time. Only loopback test harness may start this app.
"""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict
from hashlib import file_digest
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from theseus_repo_search.accepted_catalog import (
    accepted_catalog_sha256,
    load_accepted_catalog,
)
from theseus_repo_search.local_graph_cache import prepare_catalog_graph
from theseus_repo_search.retrieval import search_connection
from theseus_repo_search.split_graph_query import SplitGraphConnection
from theseus_repo_search.split_turso import split_projection_sha256
from theseus_repo_search.turso_query import query_graph

CASES = {
    "theseus-digamma": "lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero",
    "nikolaou-proof-space": "lean:PD.Primes.E'",
}
FILES = ("search.sqlite", "graph.duckdb")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def prepare(root, cache, out, executable):
    import shutil
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    out.mkdir()
    rows = {}
    for source in CASES:
        item = next(x for x in catalog.corpora if x.source_id == source)
        prepared = prepare_catalog_graph(catalog, source, repository_root=root,
                                         cache_root=cache, executable=str(executable))
        receipt = prepared.get("split")
        directory = prepared.get("directory")
        if not isinstance(receipt, dict) or not isinstance(directory, str):
            raise ValueError("invalid prepared graph receipt")  # noqa: TRY004 - malformed artifact receipt, not caller type
        require(receipt["artifact_identity"] == item.artifact_identity and
                split_projection_sha256(receipt) == item.split_projection_sha256,
                "accepted split mismatch")
        dest = out / source
        dest.mkdir()
        for name in FILES:
            shutil.copyfile(Path(directory) / name, dest / name)
        rows[source] = {"artifact_identity": item.artifact_identity,
                        "split_projection_sha256": item.split_projection_sha256,
                        "files": {n: digest(dest / n) for n in FILES}}
    manifest = {"schema": "theseus.research.prepared-split.v1",
                "catalog_sha256": accepted_catalog_sha256(catalog),
                "accepted": len(catalog.corpora), "corpora": rows}
    (out / "manifest.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")
    return manifest


class Bundle:
    def __init__(self, root, executable):
        self.root, self.executable = root, executable
        self.manifest = json.loads((root / "manifest.json").read_text())
        self.rows = self.manifest["corpora"]
        require(set(self.rows) == set(CASES), "unexpected research corpus scope")
        for source, row in self.rows.items():
            require(set(row["files"]) == set(FILES), "unexpected file inventory")
            for name in FILES:
                require(digest(root / source / name) == row["files"][name],
                        "prepared bytes changed")

    def paths(self, source):
        require(source in self.rows, "UNAVAILABLE_OUTSIDE_CANARY_SCOPE")
        return tuple(self.root / source / n for n in FILES)

    def scope(self):
        return {"scope": "EXPLICIT_RESEARCH_SUBSET", "catalog_sha256": self.manifest["catalog_sha256"],
                "accepted": self.manifest["accepted"], "available": sorted(self.rows)}

    def search(self, source, query):
        require(1 <= len(query) <= 512, "invalid query")
        db, _ = self.paths(source)
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            hits = search_connection(conn, query, mode="evidence", limit=5)
        return {"status": "FOUND" if hits else "UNKNOWN", "source_id": source,
                "artifact_identity": self.rows[source]["artifact_identity"],
                "hits": [asdict(h) for h in hits], **self.scope()}

    def context(self, source, declaration):
        db, graph = self.paths(source)
        with (
            closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn,
            SplitGraphConnection(conn, graph, executable=str(self.executable)) as split,
        ):
            result = query_graph(split, "context", declaration, depth=1,
                                 max_edges=50, token_budget=4000)
        return {"source_id": source, "artifact_identity": self.rows[source]["artifact_identity"],
                "context": result, **self.scope()}


def preview_security(host):
    require(isinstance(host, str) and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.vercel\.app", host),
            "missing or invalid deployment hostname")
    return TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                     allowed_hosts=[host], allowed_origins=["https://" + host])


def create_app(bundle, *, transport_security=None, journal=None, revision=None, sender=None, federation=None):
    mcp = MCPServer("Repo Search prepared-split research canary")
    if journal is not None:
        from journal_tools import record_query, register
        require(isinstance(revision,str) and re.fullmatch(r"[0-9a-f]{40}",revision),
                "exact revision required")
        register(mcp,journal)

    def invoke(operation, call, *args):
        if journal is None:
            return call(*args)
        return record_query(journal,revision,operation,call,*args,sender=sender)

    @mcp.tool()
    def portable_scope() -> dict:
        """Explicit two-corpus research scope, not full federation."""
        return bundle.scope()

    @mcp.tool()
    def portable_search(source: str, query: str) -> dict:
        """Read only one prepared corpus; no network or silent fallback."""
        return invoke('search',bundle.search,source,query)

    @mcp.tool()
    def portable_context(source: str, declaration: str) -> dict:
        """Read bounded context from prepared split graph."""
        return invoke('context',bundle.context,source,declaration)

    if federation is not None:
        from federation_tools import register_federation
        def invoke_federated(operation, call, *args):
            if journal is None:
                return call(*args)
            return record_query(journal,revision,operation,call,*args,
                                sender=sender,runtime="federated-preview")
        register_federation(mcp, federation, invoke_federated)

    return mcp.streamable_http_app(stateless_http=True, json_response=True,
                                   transport_security=transport_security)
