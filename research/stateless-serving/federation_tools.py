"""Private MCP retrieval backed by existing federation and graph semantics."""
import sqlite3
from argparse import Namespace
from contextlib import contextmanager
from typing import Literal

from mcp.types import ToolAnnotations
from pydantic import StrictInt

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256
from theseus_repo_search.cli import (
    _error_payload,
    _turso_graph_payload,
    agent_search_payload,
)
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.generated_source_links import SourceLinks
from theseus_repo_search.helper_discovery import (
    CONTEXT_DEPTH,
    CONTEXT_MAX_EDGES,
    CONTEXT_TOKEN_BUDGET,
    compose_discovery,
    validate_discovery_limit,
)
from theseus_repo_search.helper_evidence_packet import (
    assemble_packet,
    validate_packet_bounds,
)
from theseus_repo_search.helper_evidence_selection import (
    select_evidence,
    validate_selection,
)
from theseus_repo_search.helper_graph_ranking import (
    rank_branches,
    validate_ranking_request,
)
from theseus_repo_search.kusto_query import reach
from theseus_repo_search.split_graph_query import SplitGraphConnection
from theseus_repo_search.turso_query import (
    query_graph,
    search_reader_catalog,
    verify_corpus_connection,
)

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)


def graph_unconfigured():
    raise RepoSearchError("UNAVAILABLE_KUSTO_AUTH", "graph reader not configured")


class Federation:
    def __init__(self, catalog, reader, graph_client=graph_unconfigured, *, graphs=None, executable="duckdb", graph_connection=None, source_link_reader=None, catalog_search=None, search_connection_factory=None, lexical_backend="turso"):
        self.catalog = catalog
        self.reader = reader
        self.graph_client = graph_client
        self.graphs, self.executable = graphs, executable
        self.graph_connection = graph_connection
        self.source_link_reader = source_link_reader
        self.catalog_search = catalog_search
        self.search_connection_factory = search_connection_factory
        self.lexical_backend = lexical_backend

    @contextmanager
    def _open_search(self, item):
        if self.search_connection_factory is not None:
            with self.search_connection_factory(item) as reader:
                yield reader
        else:
            yield verify_corpus_connection(item, self.reader(item))

    @contextmanager
    def _open_connection(self, item):
        if self.graph_connection is not None:
            with self._open_search(item) as reader, self.graph_connection(item, reader) as conn:
                yield conn
            return
        if self.graphs is None:
            raise RepoSearchError("UNAVAILABLE_LOCAL_GRAPH","prepared graph bundle not configured")
        with (self.graphs.open_graph(item) as graph,
              self._open_search(item) as reader,
              SplitGraphConnection(reader,graph,executable=self.executable) as conn):
            yield conn

    def query(self, operation, query, source_id, limit, mode, grouped, depth, graph_limit, reverse, ranking="local-rank"):
        args = Namespace(operation=operation, query=query, source_id=source_id,
                         limit=limit, mode=mode, grouped=grouped, depth=depth,
                         graph_limit=graph_limit, reverse=reverse, ranking=ranking)
        def default_search(c, **kwargs):
            return search_reader_catalog(c,self.reader,workers=8,retry_timeout=True,**kwargs)
        return agent_search_payload(args, self.catalog,
            search_catalog=self.catalog_search if self.catalog_search is not None else default_search,
            graph_client=self.graph_client, lexical_backend=self.lexical_backend)

    def reach(self, source_id, declaration, depth, limit, reverse):
        """Read a known declaration directly in the accepted Kusto graph."""
        base = {"backend": "kusto", "lexical_status": "NOT_RUN",
                "catalog_sha256": accepted_catalog_sha256(self.catalog)}
        item = next((x for x in self.catalog.corpora if x.source_id == source_id), None)
        try:
            if item is None:
                raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "source not in accepted catalog")
            if (not isinstance(declaration, str) or not declaration.startswith("lean:")
                    or not 5 < len(declaration) <= 512 or "\x00" in declaration
                    or type(depth) is not int or not 1 <= depth <= 3
                    or type(limit) is not int or not 1 <= limit <= 500
                    or type(reverse) is not bool):
                raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "reach requires an exact Lean ID, depth 1..3, limit 1..500")
            result = reach(item, self.graph_client(), declaration, depth=depth, limit=limit, reverse=reverse)
            return {**result, **base, "graph_status": result["status"],
                    "searched_corpora": 1, "unavailable_corpora": 0}
        except RepoSearchError as exc:
            error = _error_payload(exc)
            binding = {} if item is None else {"source_id": item.source_id, "artifact_identity": item.artifact_identity}
            return {**error, **base, **binding, "graph_status": error["status"],
                    "searched_corpora": 0, "unavailable_corpora": int(item is not None),
                    "graph_unavailable": [{"source_id": item.source_id, "code": exc.code}] if item else [],
                    "complete_within_scope": False}

    def context(self, source_id, declaration, *, source_links: SourceLinks | None = None):
        """Run context with an optional trusted, operator-injected sidecar.

        The MCP tool intentionally does not expose sidecar paths, pins or link
        objects to callers; only a configured trusted reader may supply links.
        """
        try:
            item = next((x for x in self.catalog.corpora if x.source_id==source_id),None)
            if item is None:
                raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG","source not in accepted catalog")
            source_links_loader = None
            if source_links is None and self.source_link_reader is not None:
                reader = self.source_link_reader
                source_links_loader = lambda missing_node_ids: reader(item, missing_node_ids)
            with self._open_connection(item) as conn:
                result = query_graph(conn,"context",declaration,depth=CONTEXT_DEPTH,
                    max_edges=CONTEXT_MAX_EDGES,token_budget=CONTEXT_TOKEN_BUDGET,
                    source_links=source_links, source_links_loader=source_links_loader)
                return _turso_graph_payload(result,conn,item,self.catalog)
        except RepoSearchError as exc:
            return _error_payload(exc)
        except TimeoutError:
            return _error_payload(RepoSearchError("UNAVAILABLE_LOCAL_GRAPH","context timed out"))
        except (OSError,sqlite3.Error):
            return _error_payload(RepoSearchError("UNAVAILABLE_LOCAL_GRAPH","prepared graph unavailable"))

    def structural_evidence(self, source_id, target, candidates, operation, depth, max_edges,
                            token_budget, max_bytes, objective, algorithm):
        try:
            validate_ranking_request(target,candidates,depth,max_edges)
            validate_packet_bounds(token_budget,max_bytes)
            if operation not in ("rank","packet","select"):
                raise RepoSearchError("BLOCKED_QUERY_BOUNDS","unknown structural evidence operation")
            if operation == "select":
                validate_selection(objective,algorithm,len(candidates),token_budget,max_bytes)
            item = next((x for x in self.catalog.corpora if x.source_id == source_id),None)
            if item is None:
                raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG","source not in accepted catalog")
            with self._open_connection(item) as conn:
                reverse = query_graph(conn,"rdeps",target,depth=depth,max_edges=max_edges)
                ranking = rank_branches(self.catalog,source_id,target,candidates,
                    _turso_graph_payload(reverse,conn,item,self.catalog),depth=depth,max_edges=max_edges)
                if operation == "rank":
                    return ranking
                context = query_graph(conn,"context",target,depth=0,token_budget=token_budget)
                source = _turso_graph_payload(context,conn,item,self.catalog)
                if operation == "packet":
                    return assemble_packet(ranking,source,source_token_budget=token_budget,max_bytes=max_bytes)
                return select_evidence(ranking,source,objective=objective,algorithm=algorithm,
                    source_token_budget=token_budget,max_bytes=max_bytes)
        except RepoSearchError as exc:
            return _error_payload(exc)
        except TimeoutError:
            return _error_payload(RepoSearchError("UNAVAILABLE_LOCAL_GRAPH","structural evidence timed out"))
        except (OSError,sqlite3.Error):
            return _error_payload(RepoSearchError("UNAVAILABLE_LOCAL_GRAPH","prepared graph unavailable"))

    def discover(self,query,source_id,mode,context_limit):
        validate_discovery_limit(context_limit)
        result = self.query("discover",query,source_id,5,mode,False,2,30,False)
        return compose_discovery(self.catalog,result,self.context,context_limit=context_limit)


def register_federation(mcp, federation, invoke):
    @mcp.tool(annotations=READ)
    def repo_search(query: str, source_id: str | None=None, limit: StrictInt=10,
                    mode: Literal["evidence","discovery"]="discovery", grouped: bool=False,
                    ranking: Literal["local-rank","coverage"]="local-rank") -> dict:
        """Search accepted corpora with explicit unavailable coverage. Opt into ranking=coverage for discovery queries; default local-rank unchanged."""
        return invoke("search",federation.query,"search",query,source_id,limit,mode,grouped,2,30,False,ranking)

    @mcp.tool(annotations=READ)
    def repo_graph_search(query: str, source_id: str | None=None, limit: StrictInt=5,
                          mode: Literal["evidence","discovery"]="discovery", grouped: bool=False,
                          depth: StrictInt=2, graph_limit: StrictInt=30, reverse: bool=False) -> dict:
        """Expand bounded lexical declaration seeds with existing Kusto reachability."""
        return invoke("graph-search",federation.query,"graph-search",query,source_id,limit,mode,grouped,depth,graph_limit,reverse)

    @mcp.tool(annotations=READ)
    def repo_reach(source_id: str, declaration: str, depth: StrictInt=2,
                   limit: StrictInt=30, reverse: bool=False) -> dict:
        """Direct bounded Kusto reachability for an observed exact lean: ID in one accepted corpus. No lexical lookup or source text; missing root is not global absence."""
        return invoke("reach", federation.reach, source_id, declaration, depth, limit, reverse)

    @mcp.tool(annotations=READ)
    def repo_discover(query: str, source_id: str | None=None,
                      mode: Literal["evidence","discovery"]="discovery", context_limit: StrictInt=2) -> dict:
        """Bounded structural discovery and exact source context; explicit omissions."""
        return invoke("discover",federation.discover,query,source_id,mode,context_limit)

    @mcp.tool(annotations=READ)
    def repo_context(source_id: str, declaration: str) -> dict:
        """Exact bounded context from verified lexical and graph projections."""
        return invoke("context",federation.context,source_id,declaration)


    @mcp.tool(annotations=READ)
    def repo_structural_evidence(source_id: str, target: str, candidates: list[str],
                                 operation: Literal["rank","packet","select"]="rank",
                                 depth: StrictInt=2, max_edges: StrictInt=100,
                                 token_budget: StrictInt=2000, max_bytes: StrictInt=32768,
                                 objective: Literal["edges","paths","entrances"]="edges",
                                 algorithm: Literal["exact","greedy"]="greedy") -> dict:
        """Analyze observed exact Lean IDs in one accepted corpus. Rank witnessed reverse value-dependency paths to target, assemble reversible evidence packets, or select whole paths under an explicit structural budget. Not proof search or semantic similarity. 1..32 distinct candidates (exact selection <=12), depth 0..5, edges 1..500. Unwitnessed is not global absence."""
        return invoke("structural-evidence",federation.structural_evidence,source_id,target,candidates,
                      operation,depth,max_edges,token_budget,max_bytes,objective,algorithm)
