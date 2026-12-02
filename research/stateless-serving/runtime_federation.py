"""Fixed Preview deployment configuration; no management credentials."""
from graph_bundle import GraphBundle
from federation_tools import Federation
from runtime_kusto import request_graph_client
from runtime_turso import request_vault_reader
from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.turso_group_reader import TursoGroupReader


def unavailable_reader(item):
    raise RepoSearchError("UNAVAILABLE_TURSO_AUTH", "group reader not configured")


def configured_federation(root, env):
    if not (root/"graphs").is_dir():
        return None
    catalog = load_accepted_catalog(root/"graphs/accepted-corpora.json")
    graphs = GraphBundle(catalog,root/"graphs")
    static = env.get("REPO_SEARCH_TURSO_SECRET_SOURCE", "static") == "static"
    token = env.get("REPO_SEARCH_TURSO_READ_TOKEN") if static else None
    reader = TursoGroupReader(catalog,hostname_suffix="-saymondzen.aws-eu-central-1.turso.io",
                              token=token) if token else unavailable_reader
    return Federation(catalog,reader,graphs=graphs,executable=str(root/"bin/duckdb"))

def request_federation(base, env, headers):
    """Reuse static projections; bind each workload reader to this request."""
    if base is None:
        return None
    source = env.get("REPO_SEARCH_TURSO_SECRET_SOURCE", "static")
    reader = unavailable_reader
    if source == "key-vault":
        reader = request_vault_reader(base.catalog, env, headers)
    if source == "static":
        reader = base.reader
    return Federation(base.catalog, reader,
                      graph_client=request_graph_client(env, headers),
                      graphs=base.graphs, executable=base.executable)
