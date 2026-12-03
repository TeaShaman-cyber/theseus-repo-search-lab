"""Private MCP retrieval backed by existing federation and graph semantics."""
from argparse import Namespace
import sqlite3
from typing import Literal
from pydantic import StrictInt
from mcp.types import ToolAnnotations
from theseus_repo_search.cli import agent_search_payload, _error_payload, _turso_graph_payload, _multicorpus_payload
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.helper_graph_ranking import rank_branches, validate_ranking_request
from theseus_repo_search.helper_evidence_packet import assemble_packet, validate_packet_bounds
from theseus_repo_search.helper_evidence_selection import select_evidence, validate_selection
from theseus_repo_search.turso_query import search_reader_catalog, verify_corpus_connection, query_graph
from theseus_repo_search.split_graph_query import SplitGraphConnection
from theseus_repo_search.helper_discovery import (compose_discovery, validate_discovery_limit,
    CONTEXT_DEPTH, CONTEXT_MAX_EDGES, CONTEXT_TOKEN_BUDGET)

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)


def graph_unconfigured():
    raise RepoSearchError("UNAVAILABLE_KUSTO_AUTH", "graph reader not configured")


class Federation:
    def __init__(self, catalog, reader, graph_client=graph_unconfigured, *, graphs=None, executable="duckdb", pages=None):
        self.catalog = catalog
        self.reader = reader
        self.graph_client = graph_client
        self.graphs, self.executable = graphs, executable
        self.pages = pages

    def query(self, operation, query, source_id, limit, mode, grouped, depth, graph_limit, reverse, ranking="local-rank"):
        args = Namespace(operation=operation, query=query, source_id=source_id,
                         limit=limit, mode=mode, grouped=grouped, depth=depth,
                         graph_limit=graph_limit, reverse=reverse, ranking=ranking)
        return agent_search_payload(args, self.catalog,
            search_catalog=lambda c, **kwargs: search_reader_catalog(c,self.reader,workers=8,**kwargs),
            graph_client=self.graph_client)

    def capture(self, query, source_id, candidate_budget, page_size, mode, grouped, ranking):
        args = Namespace(query=query, source_id=source_id, limit=page_size, mode=mode)
        result = search_reader_catalog(self.catalog,self.reader,query=query,source_id=source_id,
            limit=page_size,mode=mode,grouped=grouped,ranking=ranking,workers=8,snapshot_budget=candidate_budget)
        return _multicorpus_payload(args,result,catalog=self.catalog)

    def search_start(self, query, source_id, candidate_budget, page_size, mode, grouped, ranking, route):
        try:
            if type(candidate_budget) is not int or not 1<=candidate_budget<=50 or not 1<=len(query)<=512:
                raise RepoSearchError("BLOCKED_QUERY_BOUNDS","query length 1..512 and candidate budget 1..50 required")
            if ranking not in ("local-rank","coverage") or (ranking=="coverage" and mode!="discovery"):
                raise RepoSearchError("BLOCKED_QUERY_BOUNDS","coverage ranking requires discovery mode")
            self.pages.admission(page_size,route)
            payload=self.capture(query,source_id,candidate_budget,page_size,mode,grouped,ranking)
            return self.pages.start(payload,page_size,route)
        except RepoSearchError as exc:
            return _error_payload(exc)
        except (OSError,sqlite3.Error):
            return _error_payload(RepoSearchError("UNAVAILABLE_SEARCH_SNAPSHOT","snapshot store unavailable"))

    def context(self, source_id, declaration):
        try:
            item = next((x for x in self.catalog.corpora if x.source_id==source_id),None)
            if item is None:
                raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG","source not in accepted catalog")
            if self.graphs is None:
                raise RepoSearchError("UNAVAILABLE_LOCAL_GRAPH","prepared graph bundle not configured")
            with self.graphs.open_graph(item) as graph:
                reader = verify_corpus_connection(item,self.reader(item))
                with SplitGraphConnection(reader,graph,executable=self.executable) as conn:
                    result = query_graph(conn,"context",declaration,depth=CONTEXT_DEPTH,
                        max_edges=CONTEXT_MAX_EDGES,token_budget=CONTEXT_TOKEN_BUDGET)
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
            if self.graphs is None:
                raise RepoSearchError("UNAVAILABLE_LOCAL_GRAPH","prepared graph bundle not configured")
            with self.graphs.open_graph(item) as graph:
                reader = verify_corpus_connection(item,self.reader(item))
                with SplitGraphConnection(reader,graph,executable=self.executable) as conn:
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


    if federation.pages is not None:
        @mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False))
        def repo_search_start(query: str, source_id: str | None=None,
                              candidate_budget: StrictInt=20, page_size: StrictInt=5,
                              mode: Literal["evidence","discovery"]="discovery", grouped: bool=False,
                              ranking: Literal["local-rank","coverage"]="coverage",
                              route: Literal["raw","formal"]="raw") -> dict:
            """Search once and retain the bounded result roster for 15 minutes. Returns the first page and continuation cursor. Candidate budget 1..50 per corpus, page size 1..10, at most eight live snapshots per owner. The route label records whether the supplied query is original or caller-reformulated; it does not rewrite it. Grouping preserves occurrence provenance. Stores query and result data in the configured temporary snapshot store."""
            return federation.search_start(query,source_id,candidate_budget,page_size,mode,grouped,ranking,route)

        @mcp.tool(annotations=READ)
        def repo_search_page(cursor: str) -> dict:
            """Read the next page of a retained result roster. Does not repeat corpus search or renew expiration. Exhaustion means the bounded snapshot ended, not corpus completeness."""
            return federation.pages.read(cursor)
