"""Fixed Preview deployment configuration; no management credentials."""
from graph_bundle import GraphBundle
from federation_tools import Federation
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
    token = env.get("REPO_SEARCH_TURSO_READ_TOKEN")
    reader = TursoGroupReader(catalog,hostname_suffix="-saymondzen.aws-eu-central-1.turso.io",
                              token=token) if token else unavailable_reader
    return Federation(catalog,reader,graphs=graphs,executable=str(root/"bin/duckdb"))
