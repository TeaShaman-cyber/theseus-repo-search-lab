"""Fixed Preview deployment configuration; no management credentials."""
from federation_tools import Federation
from gce_catalog import configured_catalog_reader
from graph_bundle import GraphBundle, GraphProjectionSet
from runtime_kusto import request_graph_client
from runtime_layerbase import layerbase_connection, load_bundled_catalog, load_catalog
from runtime_postgres import configured_postgres
from runtime_reserve import configured_reserve

from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.reviewed_source_links import reviewed_source_links
from theseus_repo_search.turso_group_reader import TursoGroupReader


def unavailable_reader(item):
    raise RepoSearchError("UNAVAILABLE_TURSO_AUTH", "group reader not configured")


def _lexical_backend(env):
    selected = env.get("REPO_SEARCH_LEXICAL_BACKEND", "turso")
    if selected not in ("turso", "postgres"):
        raise RepoSearchError("BLOCKED_QUERY_PROFILE", "unknown lexical backend")
    return selected


def configured_federation(root, env):
    backend = _lexical_backend(env)
    if env.get("REPO_SEARCH_GRAPH_BACKEND") == "layerbase":
        return None  # Select a fresh snapshot after request authentication.
    if not (root/"graphs").is_dir():
        if backend == "postgres":
            raise RepoSearchError("UNAVAILABLE_LOCAL_GRAPH", "configured graph bundle missing")
        return None
    catalog = load_accepted_catalog(root/"graphs/accepted-corpora.json")
    graphs = GraphBundle(catalog,root/"graphs")
    return _configured_reader(catalog, graphs, env, str(root/"bin/duckdb"))


def configured_generation(catalog, manifest, open_blob, env, executable):
    """Build a federation from one validated snapshot, without deployment-local data."""
    graphs = GraphProjectionSet(catalog, manifest, open_blob)
    return _configured_reader(catalog, graphs, env, executable)


def _configured_reader(catalog, graphs, env, executable, graph_connection=None):
    if _lexical_backend(env) == "postgres":
        use_gce = env.get("REPO_SEARCH_POSTGRES_PROFILE") == "gce-https"
        if use_gce and env.get("VERCEL_ENV") != "preview":
            raise RepoSearchError("BLOCKED_QUERY_PROFILE", "GCE catalog candidate requires Preview")
        postgres = configured_catalog_reader(catalog, env) if use_gce else configured_postgres(catalog, env)
        return Federation(catalog, None, graphs=graphs, executable=executable,
                          graph_connection=graph_connection, catalog_search=postgres.search_catalog,
                          search_connection_factory=postgres.open, lexical_backend="postgres",
                          reserve_search=None if use_gce else configured_reserve(catalog, env),
                          lexical_route="gce-reserve" if use_gce else None)
    token = env.get("REPO_SEARCH_TURSO_READ_TOKEN")
    reader = TursoGroupReader(catalog,hostname_suffix="-saymondzen.aws-eu-central-1.turso.io",
                              token=token) if token else unavailable_reader
    return Federation(catalog,reader,graphs=graphs,executable=executable, graph_connection=graph_connection)

def request_federation(base, env, headers):
    """Reuse static readers; keep workload identity scoped to this request."""
    if env.get("REPO_SEARCH_GRAPH_BACKEND") == "layerbase":
        graph_connection = layerbase_connection(env.get("REPO_SEARCH_LAYERBASE_DSN"))
        catalog = (load_bundled_catalog() if env.get("REPO_SEARCH_POSTGRES_PROFILE") == "gce-https"
                   else load_catalog())
        base = _configured_reader(catalog, None, env, "duckdb", graph_connection)
    elif base is not None and base.lexical_backend == "postgres" and env.get("REPO_SEARCH_LEXICAL_BACKEND") == "postgres":
        base = _configured_reader(base.catalog, base.graphs, env, base.executable,
                                  base.graph_connection)
    if base is None:
        return None
    return Federation(base.catalog, base.reader,
                      graph_client=request_graph_client(env, headers),
                      graphs=base.graphs, executable=base.executable, graph_connection=base.graph_connection,
                      catalog_search=base.catalog_search, search_connection_factory=base.search_connection_factory,
                      lexical_backend=base.lexical_backend, reserve_search=base.reserve_search, lexical_route=base.lexical_route,
                      source_link_reader=(reviewed_source_links if env.get("REPO_SEARCH_GRAPH_BACKEND") == "layerbase" else base.source_link_reader))
