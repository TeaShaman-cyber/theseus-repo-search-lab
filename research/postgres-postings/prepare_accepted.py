"""Recover an accepted release and export its verified logical split."""
import json
from pathlib import Path

from export import _export_verified
from verify import prepare

from theseus_repo_search.accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
    load_accepted_catalog,
)
from theseus_repo_search.intake_candidate import IntakeCandidate, load_intake_candidate
from theseus_repo_search.multicorpus import ensure_local_corpus
from theseus_repo_search.split_projection import (
    build_split_projection,
    split_projection_sha256,
)


def prepare_accepted(root: Path, work: Path, source_id: str) -> AcceptedCorpus:
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    item = next((entry for entry in catalog.corpora if entry.source_id == source_id), None)
    if item is None or item.split_projection_sha256 is None:
        raise ValueError("source is not a split-pinned accepted corpus")
    _prepare(root, work, catalog, item)
    return item


def _prepare(root: Path, work: Path, catalog: AcceptedCatalog, item: AcceptedCorpus,
             *, gh_executable: str = "gh") -> None:
    state = ensure_local_corpus(catalog, item.source_id, repository_root=root,
                                cache_root=work / "cache", gh_executable=gh_executable)
    receipt = build_split_projection(state.db_path, work / "split", state.projection_fingerprint)
    if split_projection_sha256(receipt) != item.split_projection_sha256:
        raise ValueError("rebuilt logical split differs from accepted pin")
    _export_verified(item, work / "split", work / "stage", receipt)
    prepare(work / "split/search.sqlite", work)


def prepare_candidate(root: Path, work: Path, source_id: str,
                      *, gh_executable: str = "gh") -> IntakeCandidate:
    """Prepare private files only; this does not authorize or perform a cloud load."""
    candidate = load_intake_candidate(root, source_id)
    _prepare(root, work, candidate.catalog, candidate.item, gh_executable=gh_executable)
    return candidate


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    work = Path.cwd()
    source_id = (work / "source-id.txt").read_text(encoding="utf-8").strip()
    prepare_accepted(root, work, source_id)
    print(json.dumps(json.loads((work / "stage/manifest.json").read_text()), sort_keys=True))


if __name__ == "__main__":
    main()
