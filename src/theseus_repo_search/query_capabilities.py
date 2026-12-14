"""Public, offline description of the existing read-only research interface."""
from __future__ import annotations

from .accepted_catalog import AcceptedCatalog, accepted_catalog_sha256

# Names are public CLI operations, not provider-specific commands.
_OPERATIONS = (
    ("startup", "Compact offline architecture, catalog and verification map", (), "query startup"),
    ("freshness", "Explicit read-only comparison of local CLI revision and catalog with canonical main (network to GitHub only)", (), "query freshness"),
    ("capabilities", "Describe research operations without connecting to any backend", (), "query capabilities"),
    ("corpora", "List accepted corpus identities (not live availability)", (), "query corpora"),
    ("search", "Find declarations or source text without graph expansion", ("turso",), "query search 'spectral measure' --limit 5"),
    ("search-page", "Read a fixed local search snapshot page without backend calls", (), "query search-page snapshot.json"),
    ("graph-search", "Discover mathematical structure: search and expand dependency neighborhoods", ("turso", "kusto"), "query graph-search 'spectral measure' --limit 5 --depth 2"),
    ("discover", "Combine bounded structural discovery and up to two exact source contexts", ("turso", "kusto", "local-duckdb"), "query discover 'spectral measure' --context-limit 2"),
    ("reach", "Explore reachable declarations from a known root in one corpus", ("kusto",), "query reach zeta23 Zeta23.XiPrime.coeffMoments_atV --depth 3"),
    ("reach-all", "Compare known declarations across independent corpus graphs", ("kusto",), "query reach-all Zeta23.XiPrime.coeffMoments_atV --depth 2"),
    ("deps", "Typed dependency edges of a known declaration", ("turso", "local-duckdb"), "query deps zeta23 Zeta23.XiPrime.coeffMoments_atV"),
    ("rdeps", "Typed dependency edges in reverse: locate uses", ("turso", "local-duckdb"), "query rdeps zeta23 Zeta23.XiPrime.GzMoments"),
    ("path", "Find a bounded typed path between two declarations in one corpus", ("turso", "local-duckdb"), "query path zeta23 Zeta23.XiPrime.coeffMoments_atV Zeta23.XiPrime.CoeffMoments"),
    ("context", "Bounded source context with typed edges and provenance", ("turso", "local-duckdb"), "query context zeta23 Zeta23.XiPrime.coeffMoments_atV --token-budget 2000"),
    ("select-proofs", "Offline strict selection of 1..32 exact declaration IDs against retained reviewed audits; unregistered candidates UNKNOWN", (), "query select-proofs nikolaou-proof-space --artifact 15f44f717861a3e22e1dba781f3285ec5f7e90f210ab0f79f4f7656d024cae5b --revision c8c2fcf8df475c804a4940b0325832962e6f2737 --candidate lean:PD.Gauss.I"),
    ("select-evidence", "Select whole witnessed paths by explicit structural objective (exact: 1..12 candidates; greedy: 1..32 candidates; envelope: 1..262144 bytes; source: 1..4000 estimated tokens)", ("turso", "local-duckdb"), "query select-evidence clrs-lean lean:CLRS.Chapter22.Graph.kahnAux_sound --candidate lean:CLRS.Chapter22.Graph.topologicalSort_isTopologicalOrder --objective edges --algorithm exact"),
    ("evidence-packet", "Assemble reversible ranked paths and target source in a bounded packet", ("turso", "local-duckdb"), "query evidence-packet clrs-lean lean:CLRS.Chapter22.Graph.kahnAux_sound --candidate lean:CLRS.Chapter22.Graph.topologicalSort_isTopologicalOrder"),
    ("rank-branches", "Rank explicit exact candidates by witnessed value-dependency distance to a target", ("turso", "local-duckdb"), "query rank-branches clrs-lean lean:CLRS.Chapter22.Graph.kahnAux_sound --candidate lean:CLRS.Chapter22.Graph.topologicalSort_isTopologicalOrder"),
    ("path-context", "Combine a bounded typed path and exact target source (no neighbor context)", ("turso", "local-duckdb"), "query path-context poincare-proof-endpoints PoincareMT.topologicalPoincareSkeleton PoincareMT.m75SmoothPoincare"),
    ("overlap", "Find short-name overlap candidates, not mathematical equivalence", ("turso",), "query overlap --limit 10"),
)

QUERY_DESCRIPTION = (
    "Read-only mathematical research. Start with discover for structural discovery and bounded source context; "
    "use reach/reach-all for known roots and context for source evidence. "
    "Use search alone for text retrieval. Run startup for the compact map, capabilities for details."
)


def operation_help(name: str) -> str:
    return next(description for op, description, _, _ in _OPERATIONS if op == name)


def query_capabilities(*, lexical_backend: str = "turso", graph_backend: str = "local-duckdb") -> dict[str, object]:
    selected = {"turso": lexical_backend, "local-duckdb": graph_backend}
    return {
        "schema": "theseus.repo-search.query-capabilities.v1",
        "read_only": True,
        "availability": "NOT_CHECKED",
        "description": QUERY_DESCRIPTION,
        "operations": [
            {"name": name, "description": description, "backends": [selected.get(b, b) for b in backends],
             "example": "repo-search " + example}
            for name, description, backends, example in _OPERATIONS
        ],
        "research_routes": {
            "discover_structure": ["discover"],
            "compare_known_declarations": ["reach-all", "context"],
            "inspect_typed_dependencies": ["deps", "rdeps", "path", "context"],
            "find_path_and_target_source": ["path-context"],
            "select_retained_proofs": ["select-proofs"],
            "select_graph_evidence": ["select-evidence"],
            "assemble_graph_evidence": ["evidence-packet"],
            "rank_graph_branches": ["rank-branches"],
            "find_text": ["search"],
            "find_overlap_candidates": ["overlap", "context"],
        },
        "routing": {
            "search": "Experimental --ranking coverage (discovery only) reranks bounded hint/text candidates by common literal query coverage before final Top-K/grouping. Default local-rank unchanged. Optional --snapshot PATH --candidate-budget 1..50 separates captured candidate depth from page size (--limit); creates a private local file, not a backend write.",
            "graph-search": lexical_backend + " lexical Top-K followed by native Kusto reachability, at most 10 seeds, depth 1..3, graph-limit 1..50 per seed. Optional --grouped factors exact lexical text before global Top-K; graph expansion is representative-only. Group occurrences inherit hits[i] except text, remove omit keys, then apply overrides.",
            "discover": "Fixed graph-search limit 5, depth 2, graph-limit 30. Discovery mode uses literal coverage and exact-text grouping; enriches only graph-bound exact or full literal matches, reports skipped partial hits. Evidence mode unchanged. Up to 2 contexts, depth 1, max-edges 30, 1000 estimated source tokens; preserves omissions and independent statuses.",
            "reach": "Native Kusto reachability, depth 1..3, limit 1..500.",
            "reach-all": "Independent native Kusto reachability per corpus, depth 1..3, limit 1..500 per corpus.",
            "typed_graph": lexical_backend + " source metadata/text plus " + graph_backend + " graph for split entries; full entries require legacy Turso.",
        },
        "motherduck_role": "Verified graph storage for split intake, not a warm query backend.",
        "boundaries": [
            "Capabilities describe supported operations, not configured credentials or live availability.",
            "Inspect status, lexical_status, graph_status, unavailable counts, and completeness where returned; zero exit is not proof of completeness.",
            "No silent backend fallback. A graph-search failure preserves lexical evidence and reports degraded graph coverage.",
            "Reachability covers indexed graphs and selected depth, not all imported dependencies; no invented cross-corpus edges.",
            "Lexical hits, overlap and graph paths are research evidence, not proof certification or mathematical equivalence.",
        ],
    }


def query_startup(catalog: AcceptedCatalog | None, *, lexical_backend: str = "turso", graph_backend: str = "local-duckdb") -> dict[str, object]:
    """Small local orientation receipt; never imply a live provider check."""
    selected = {"turso": lexical_backend, "local-duckdb": graph_backend}
    components = {
        lexical_backend: {
            "role": "Lexical search and source evidence" + ("; full-entry graph compatibility" if lexical_backend == "turso" else ""),
            "check": "query search CovByVAdd --mode evidence --limit 5; inspect unavailable_corpora",
        },
        "kusto": {
            "role": "Analytical graph reachability",
            "check": "query reach-all ConjectureOfMarton.theorem_1_2 --depth 2 --limit 20; inspect per-corpus status",
        },
        graph_backend: {
            "role": "Disposable split graph serving" if graph_backend == "local-duckdb" else "Verified remote compact graph serving",
            "check": "query deps and context on a selected split corpus; verify graph identity",
        },
        "motherduck": {
            "role": "Verified split graph storage, not warm query serving",
            "check": "Read-only table inventory and artifact/pin identity via governed launcher",
        },
        "immutable-releases": {
            "role": "Accepted artifact recovery authority",
            "check": "Verify release, assets and accepted fingerprint before recovery or selection",
        },
    }
    catalog_summary: dict[str, object] = {"status": "NOT_CONFIGURED"}
    if catalog is not None:
        split = sum(item.split_projection_sha256 is not None for item in catalog.corpora)
        catalog_summary = {
            "status": "VALIDATED",
            "accepted": len(catalog.corpora),
            "split": split,
            "full": len(catalog.corpora) - split,
            "sha256": accepted_catalog_sha256(catalog),
        }
    return {
        "schema": "theseus.repo-search.startup.v1",
        "availability": "NOT_CHECKED",
        "catalog": catalog_summary,
        "components": {
            name: {
                **info,
                "operations": [op for op, _, backends, _ in _OPERATIONS if name in [selected.get(b, b) for b in backends]],
            }
            for name, info in components.items()
        },
        "qa": "./tools/dev/check; exact-head CI/review; relevant live query and recovery checks",
        "boundary": "Search-only; no proof certification or silent fallback. Report unchecked components explicitly.",
        "discovery": "repo-search query discover QUERY",
        "details": "repo-search query capabilities",
    }
