from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TypeVar

from scripts.consume_accepted_release import (
    RebuildRequired,
    ReleaseEvidenceInvalid,
    verify_and_extract_release,
)

from .accepted_catalog import (
    AcceptedCatalog,
    AcceptedCorpus,
    accepted_catalog_sha256,
    corpus_payload,
)
from .artifact import artifact_identity, load_artifact
from .errors import RepoSearchError
from .fts_retry import FtsRetryReceipt
from .json_contract import strict_json_loads
from .projection import (
    SQLITE_PROJECTION_SCHEMA_VERSION,
    build_projection,
    projection_fingerprint,
)
from .retrieval import SearchHit, SearchMode, search

_LEGACY_CACHE_RECEIPT_SCHEMA = "theseus.repo-search-local-cache-verification.v1"
_CACHE_RECEIPT_SCHEMA = "theseus.repo-search-local-cache-verification.v2"
_CACHE_RECEIPT_FIELDS = frozenset(
    {
        "schema",
        "cache_identity",
        "sqlite_projection_schema_version",
        "source_id",
        "release_tag",
        "package_asset",
        "receipt_asset",
        "package_sha256",
        "receipt_sha256",
        "artifact_identity",
        "fingerprint_sha256",
        "projection_fingerprint",
        "source_descriptor_sha256",
        "runner_config_sha256",
    }
)

_LEGACY_CACHE_RECEIPT_FIELDS = (_CACHE_RECEIPT_FIELDS - {"cache_identity"}) | {"catalog_sha256"}


@dataclass(frozen=True)
class LocalCorpusState:
    source_id: str
    release_tag: str
    artifact_identity: str
    fingerprint_sha256: str
    artifact_dir: Path
    db_path: Path
    projection_fingerprint: str


@dataclass(frozen=True)
class UnavailableCorpus:
    source_id: str
    code: str
    message: str
    transport_class: str | None = None
    http_status: int | None = None
    elapsed_ms: int | None = None
    failure_stage: str | None = None
    stage_elapsed_ms: int | None = None


@dataclass(frozen=True)
class MultiCorpusHit:
    candidate_id: str
    source_id: str
    local_rank: int
    hit: SearchHit


@dataclass(frozen=True)
class MultiCorpusResult:
    catalog_sha256: str
    searched_corpora: int
    unavailable_corpora: tuple[UnavailableCorpus, ...]
    hits: tuple[MultiCorpusHit, ...]
    groups: tuple[tuple[MultiCorpusHit, ...], ...] | None = None
    candidate_count: int = 0
    group_count: int = 0
    ranking: str | None = None
    candidate_limit_per_corpus: int | None = None
    lexical_retry: FtsRetryReceipt | None = None


def _candidate_id(source_id: str, hit: SearchHit) -> str:
    if hit.declaration_id is not None:
        return f"{source_id}::{hit.declaration_id}"
    if hit.source_row_id is not None:
        return f"{source_id}::{hit.source_row_id}"
    raise RepoSearchError(
        "BLOCKED_PROJECTION_INTEGRITY",
        f"search hit for {source_id} has neither declaration_id nor source_row_id",
    )


def search_local_catalog(
    states: tuple[LocalCorpusState, ...],
    unavailable_corpora: tuple[UnavailableCorpus, ...],
    *,
    catalog_sha256: str,
    query: str,
    limit: int = 20,
    mode: SearchMode = "discovery",
) -> MultiCorpusResult:
    return federate_search(
        tuple((state.source_id, partial(search, state.db_path, query, limit=limit, mode=mode))
              for state in states), unavailable_corpora,
        catalog_sha256=catalog_sha256, limit=limit,
    )


_T = TypeVar("_T")
_R = TypeVar("_R")


def ordered_fanout(items: tuple[_T, ...], work: Callable[[_T], _R], workers: int) -> tuple[_R, ...]:
    """Bound concurrent independent reads; merge in input order, never completion order."""
    if type(workers) is not int or not 1 <= workers <= 8:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "federation workers must be 1..8")
    if workers == 1 or len(items) <= 1:
        return tuple(map(work, items))
    with ThreadPoolExecutor(max_workers=min(workers, len(items))) as pool:
        return tuple(pool.map(work, items))


def literal_coverage_counts(hits: list[MultiCorpusHit], query: str) -> tuple[int, list[int]]:
    """Count distinct literal query terms with the existing FTS tokenizer."""
    terms = tuple(dict.fromkeys(t.casefold() for t in re.findall(r"\w+", query)))
    counts = [0] * len(hits)
    if not terms or not hits:
        return len(terms), counts
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("CREATE VIRTUAL TABLE candidates USING fts5(hint,text,tokenize='unicode61')")
        conn.executemany("INSERT INTO candidates VALUES (?,?)",
                         [((h.hit.declaration_hint or "").casefold(), (h.hit.text or "").casefold())
                          for h in hits])
        for term in terms:
            for (rowid,) in conn.execute(
                "SELECT rowid FROM candidates WHERE candidates MATCH ?", (f'"{term}"',)
            ):
                counts[rowid - 1] += 1
    return len(terms), counts


def _coverage_order(hits: list[MultiCorpusHit], query: str) -> list[MultiCorpusHit]:
    """Rank the bounded candidates using common literal FTS match counts."""
    lexical = [h for h in hits if h.hit.match_mode != "exact"]
    exact = [h for h in hits if h.hit.match_mode == "exact"]
    total, counts = literal_coverage_counts(lexical, query)
    if not total or not lexical:
        return hits
    return exact + [lexical[i] for i in sorted(range(len(lexical)), key=lambda i: -counts[i])]


def federate_search(
    queries: tuple[tuple[str, Callable[[], list[SearchHit]]], ...],
    unavailable_corpora: tuple[UnavailableCorpus, ...], *, catalog_sha256: str, limit: int,
    workers: int = 1, grouped: bool = False, prefer_graph: bool = False,
    coverage_query: str | None = None,
) -> MultiCorpusResult:
    searched = 0
    unavailable = list(unavailable_corpora)
    federated: list[MultiCorpusHit] = []

    def execute(query: tuple[str, Callable[[], list[SearchHit]]]) -> list[SearchHit] | UnavailableCorpus:
        source_id, query_fn = query
        started = time.monotonic_ns()
        try:
            return query_fn()
        except RepoSearchError as exc:
            elapsed = (time.monotonic_ns() - started) // 1_000_000 if exc.transport_class else None
            return UnavailableCorpus(source_id, exc.code, str(exc),
                                     exc.transport_class, exc.http_status, elapsed,
                                     exc.failure_stage, exc.stage_elapsed_ms)
        except sqlite3.Error as exc:
            return UnavailableCorpus(source_id, "UNAVAILABLE_PROJECTION",
                                     f"SQLite projection unavailable: {exc}")

    outcomes = ordered_fanout(queries, execute, workers)
    for (source_id, _), local_hits in zip(queries, outcomes, strict=True):
        if isinstance(local_hits, UnavailableCorpus):
            unavailable.append(local_hits)
            continue
        searched += 1
        for local_rank, hit in enumerate(local_hits, start=1):
            federated.append(
                MultiCorpusHit(
                    candidate_id=_candidate_id(source_id, hit),
                    source_id=source_id,
                    local_rank=local_rank,
                    hit=hit,
                )
            )

    federated.sort(
        key=lambda item: (
            0 if item.hit.match_mode == "exact" else 1,
            item.local_rank,
            item.source_id,
            item.candidate_id,
        )
    )
    if coverage_query is not None:
        federated = _coverage_order(federated, coverage_query)
    if grouped:
        # Exact displayed lexical text, not declaration/proof identity.
        groups = _group_lexical_hits(federated)
        chosen = tuple(tuple(group) for group in groups[:max(0, limit)])
        representatives = tuple(
            next((h for h in group if h.hit.declaration_id is not None), group[0])
            if prefer_graph else group[0] for group in chosen
        )
        return MultiCorpusResult(catalog_sha256, searched, tuple(unavailable), representatives,
                                 chosen, len(federated), len(groups))
    if limit <= 0:
        selected: tuple[MultiCorpusHit, ...] = ()
    else:
        selected = tuple(federated[:limit])
    return MultiCorpusResult(
        catalog_sha256=catalog_sha256,
        searched_corpora=searched,
        unavailable_corpora=tuple(unavailable),
        hits=selected,
    )


def _group_lexical_hits(hits: list[MultiCorpusHit]) -> list[list[MultiCorpusHit]]:
    groups: list[list[MultiCorpusHit]] = []
    by_text: dict[str, list[MultiCorpusHit]] = {}
    for hit in hits:
        text = hit.hit.text
        if hit.hit.match_mode == "exact" or not text:
            groups.append([hit])
            continue
        group = by_text.get(text)
        if group is None:
            group = [hit]
            by_text[text] = group
            groups.append(group)
        else:
            group.append(hit)
    return groups


def _sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _legacy_cache_path(
    cache_root: Path,
    *,
    catalog_sha256: str,
    corpus: AcceptedCorpus,
) -> Path:
    return (
        cache_root
        / catalog_sha256
        / SQLITE_PROJECTION_SCHEMA_VERSION
        / corpus.source_id
        / corpus.artifact_identity
    )


def _runner_path(repository_root: Path, corpus: AcceptedCorpus) -> Path:
    return repository_root / (corpus.runner_config or "producer/runner.json")


def _descriptor_path(repository_root: Path, corpus: AcceptedCorpus) -> Path:
    return repository_root / corpus.source_descriptor


def _cache_identity(
    catalog: AcceptedCatalog,
    corpus: AcceptedCorpus,
    repository_root: Path,
) -> str:
    """Identify a verified full projection independently of catalog membership."""
    return _cache_identity_from_digests(
        catalog, corpus,
        descriptor_sha256=_sha256_path(_descriptor_path(repository_root, corpus)),
        runner_sha256=_sha256_path(_runner_path(repository_root, corpus)),
    )


def _cache_identity_from_digests(
    catalog: AcceptedCatalog,
    corpus: AcceptedCorpus,
    *,
    descriptor_sha256: object,
    runner_sha256: object,
) -> str:
    payload = {
        "domain": "repo-search/full-sqlite/cache-identity/v2",
        "projection_schema": SQLITE_PROJECTION_SCHEMA_VERSION,
        "catalog_schema": catalog.schema,
        "release_repository": catalog.release_repository,
        "selected_row": corpus_payload(corpus),
        "source_descriptor_sha256": descriptor_sha256,
        "runner_config_sha256": runner_sha256,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _cache_path(cache_root: Path, *, cache_identity: str) -> Path:
    return cache_root / "full-sqlite-cache-v2" / SQLITE_PROJECTION_SCHEMA_VERSION / cache_identity


def _load_cache_receipt(path: Path, *, legacy: bool = False) -> dict[str, object]:
    try:
        payload = strict_json_loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid local cache receipt: {exc}") from exc
    if not isinstance(payload, dict):
        raise TypeError("local cache receipt root must be an object")
    fields = _LEGACY_CACHE_RECEIPT_FIELDS if legacy else _CACHE_RECEIPT_FIELDS
    if frozenset(payload) != fields:
        raise ValueError("local cache receipt fields mismatch")
    schema = _LEGACY_CACHE_RECEIPT_SCHEMA if legacy else _CACHE_RECEIPT_SCHEMA
    if payload.get("schema") != schema:
        raise ValueError("unsupported local cache receipt schema")
    return payload


def _quick_check(db_path: Path) -> None:
    try:
        with sqlite3.connect(db_path) as conn:
            row = conn.execute("PRAGMA quick_check").fetchone()
    except sqlite3.Error as exc:
        raise ValueError(f"SQLite quick_check failed to execute: {exc}") from exc
    if row is None or row[0] != "ok":
        raise ValueError(
            f"SQLite quick_check failed: {None if row is None else row[0]}"
        )


def _verify_cached_state(
    final: Path,
    *,
    corpus: AcceptedCorpus,
    repository_root: Path,
    cache_identity: str,
    legacy: bool = False,
) -> LocalCorpusState:
    receipt = _load_cache_receipt(final / "verified.json", legacy=legacy)
    identity_field = "catalog_sha256" if legacy else "cache_identity"
    exact = {
        identity_field: cache_identity,
        "sqlite_projection_schema_version": SQLITE_PROJECTION_SCHEMA_VERSION,
        "source_id": corpus.source_id,
        "release_tag": corpus.release_tag,
        "package_asset": corpus.package_asset,
        "receipt_asset": corpus.receipt_asset,
        "artifact_identity": corpus.artifact_identity,
        "fingerprint_sha256": corpus.fingerprint_sha256,
    }
    for key, expected in exact.items():
        if receipt.get(key) != expected:
            raise ValueError(f"local cache {key} mismatch")

    descriptor = _descriptor_path(repository_root, corpus)
    runner = _runner_path(repository_root, corpus)
    descriptor_sha = _sha256_path(descriptor)
    runner_sha = _sha256_path(runner)
    if receipt.get("source_descriptor_sha256") != descriptor_sha:
        raise RebuildRequired(
            "REBUILD_REQUIRED: current source descriptor differs from cached producer fingerprint"
        )
    if receipt.get("runner_config_sha256") != runner_sha:
        raise RebuildRequired(
            "REBUILD_REQUIRED: current runner config differs from cached producer fingerprint"
        )

    artifact_dir = final / "release" / "artifact"
    manifest = load_artifact(artifact_dir)[0]
    if artifact_identity(manifest) != corpus.artifact_identity:
        raise ValueError("cached artifact identity mismatch")

    db_path = final / "index.sqlite"
    _quick_check(db_path)
    observed_projection = projection_fingerprint(db_path)
    if receipt.get("projection_fingerprint") != observed_projection:
        raise ValueError("cached projection fingerprint mismatch")

    return LocalCorpusState(
        source_id=corpus.source_id,
        release_tag=corpus.release_tag,
        artifact_identity=corpus.artifact_identity,
        fingerprint_sha256=corpus.fingerprint_sha256,
        artifact_dir=artifact_dir,
        db_path=db_path,
        projection_fingerprint=observed_projection,
    )


def _download_asset(
    *,
    gh_executable: str,
    repository: str,
    release_tag: str,
    asset: str,
    destination: Path,
) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            gh_executable,
            "release",
            "download",
            release_tag,
            "-R",
            repository,
            "-D",
            str(destination),
            "-p",
            asset,
        ],
        check=True,
    )
    path = destination / asset
    if not path.is_file():
        raise FileNotFoundError(f"downloaded release asset missing: {asset}")
    return path


def _build_staged_cache(
    stage: Path,
    *,
    catalog: AcceptedCatalog,
    corpus: AcceptedCorpus,
    repository_root: Path,
    cache_identity: str,
    gh_executable: str,
) -> None:
    downloads = stage / "downloads"
    archive = _download_asset(
        gh_executable=gh_executable,
        repository=catalog.release_repository,
        release_tag=corpus.release_tag,
        asset=corpus.package_asset,
        destination=downloads,
    )
    receipt_path = _download_asset(
        gh_executable=gh_executable,
        repository=catalog.release_repository,
        release_tag=corpus.release_tag,
        asset=corpus.receipt_asset,
        destination=downloads,
    )
    descriptor = _descriptor_path(repository_root, corpus)
    runner = _runner_path(repository_root, corpus)
    release_dir = stage / "release"
    verified = verify_and_extract_release(
        archive=archive,
        receipt=receipt_path,
        source_descriptor=descriptor,
        runner_config=runner,
        dest=release_dir,
    )
    if verified.get("artifact_identity") != corpus.artifact_identity:
        raise ReleaseEvidenceInvalid(
            "RELEASE_EVIDENCE_INVALID: catalog artifact identity mismatch"
        )
    if verified.get("fingerprint_sha256") != corpus.fingerprint_sha256:
        raise ReleaseEvidenceInvalid(
            "RELEASE_EVIDENCE_INVALID: catalog accepted fingerprint mismatch"
        )

    verified_identity = _cache_identity_from_digests(
        catalog, corpus,
        descriptor_sha256=verified["source_descriptor_sha256"],
        runner_sha256=verified["runner_config_sha256"],
    )
    if verified_identity != cache_identity:
        raise RebuildRequired("REBUILD_REQUIRED: producer inputs changed during cache recovery")

    db_path = stage / "index.sqlite"
    projection_fp = build_projection(release_dir / "artifact", db_path)
    _quick_check(db_path)

    cache_receipt = {
        "schema": _CACHE_RECEIPT_SCHEMA,
        "cache_identity": cache_identity,
        "sqlite_projection_schema_version": SQLITE_PROJECTION_SCHEMA_VERSION,
        "source_id": corpus.source_id,
        "release_tag": corpus.release_tag,
        "package_asset": corpus.package_asset,
        "receipt_asset": corpus.receipt_asset,
        "package_sha256": verified["package_sha256"],
        "receipt_sha256": _sha256_path(receipt_path),
        "artifact_identity": corpus.artifact_identity,
        "fingerprint_sha256": corpus.fingerprint_sha256,
        "projection_fingerprint": projection_fp,
        "source_descriptor_sha256": verified["source_descriptor_sha256"],
        "runner_config_sha256": verified["runner_config_sha256"],
    }
    (stage / "verified.json").write_text(
        json.dumps(cache_receipt, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    shutil.rmtree(downloads)


@contextmanager
def _repair_lock(final: Path):
    lock_path = final.with_name(f".{final.name}.repair-lock.sqlite")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(lock_path, timeout=30.0, isolation_level=None)
    try:
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("BEGIN IMMEDIATE")
        yield
    finally:
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
        finally:
            conn.close()


def _discard_stage(stage: Path) -> None:
    if stage.exists():
        shutil.rmtree(stage)


def _verify_existing_final(
    final: Path,
    *,
    corpus: AcceptedCorpus,
    repository_root: Path,
    cache_identity: str,
) -> LocalCorpusState | None:
    if not final.exists():
        return None
    try:
        return _verify_cached_state(
            final,
            corpus=corpus,
            repository_root=repository_root,
            cache_identity=cache_identity,
        )
    except RebuildRequired:
        raise
    except (OSError, TypeError, ValueError, RepoSearchError):
        return None


def _publish_staged_cache(
    stage: Path,
    final: Path,
    *,
    corpus: AcceptedCorpus,
    repository_root: Path,
    cache_identity: str,
) -> LocalCorpusState:
    if not final.exists():
        try:
            os.rename(stage, final)
        except OSError:
            winner = _verify_existing_final(
                final,
                corpus=corpus,
                repository_root=repository_root,
                cache_identity=cache_identity,
            )
            if winner is None:
                raise
            _discard_stage(stage)
            return winner
        return _verify_cached_state(
            final,
            corpus=corpus,
            repository_root=repository_root,
            cache_identity=cache_identity,
        )

    with _repair_lock(final):
        winner = _verify_existing_final(
            final,
            corpus=corpus,
            repository_root=repository_root,
            cache_identity=cache_identity,
        )
        if winner is not None:
            _discard_stage(stage)
            return winner

        if not final.exists():
            os.rename(stage, final)
            return _verify_cached_state(
                final,
                corpus=corpus,
                repository_root=repository_root,
                cache_identity=cache_identity,
            )

        quarantine = final.with_name(f".{final.name}.invalid-{uuid.uuid4().hex}")
        os.rename(final, quarantine)
        try:
            os.rename(stage, final)
            state = _verify_cached_state(
                final,
                corpus=corpus,
                repository_root=repository_root,
                cache_identity=cache_identity,
            )
        except Exception:
            if final.exists():
                shutil.rmtree(final)
            if quarantine.exists():
                os.rename(quarantine, final)
            raise
        shutil.rmtree(quarantine)
        return state


def _ensure_one(
    catalog: AcceptedCatalog,
    corpus: AcceptedCorpus,
    *,
    repository_root: Path,
    cache_root: Path,
    gh_executable: str,
    catalog_sha256: str,
) -> LocalCorpusState:
    identity = _cache_identity(catalog, corpus, repository_root)
    final = _cache_path(cache_root, cache_identity=identity)
    if final.exists():
        try:
            return _verify_cached_state(
                final,
                corpus=corpus,
                repository_root=repository_root,
                cache_identity=identity,
            )
        except (OSError, TypeError, ValueError, RepoSearchError):
            pass
    else:
        # Legacy receipts attest the exact old catalog only. Keep that namespace
        # usable without copying or silently promoting it across generations.
        legacy = _legacy_cache_path(cache_root, catalog_sha256=catalog_sha256, corpus=corpus)
        if legacy.exists():
            try:
                return _verify_cached_state(
                    legacy,
                    corpus=corpus,
                    repository_root=repository_root,
                    cache_identity=catalog_sha256,
                    legacy=True,
                )
            except (OSError, TypeError, ValueError, RepoSearchError):
                pass

    final.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(
        tempfile.mkdtemp(prefix=f".{corpus.artifact_identity}.staging-", dir=final.parent)
    )
    try:
        _build_staged_cache(
            stage,
            catalog=catalog,
            corpus=corpus,
            repository_root=repository_root,
            cache_identity=identity,
            gh_executable=gh_executable,
        )
        _verify_cached_state(
            stage,
            corpus=corpus,
            repository_root=repository_root,
            cache_identity=identity,
        )
        return _publish_staged_cache(
            stage,
            final,
            corpus=corpus,
            repository_root=repository_root,
            cache_identity=identity,
        )
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def ensure_local_corpus(
    catalog: AcceptedCatalog,
    source_id: str,
    *,
    repository_root: Path,
    cache_root: Path,
    gh_executable: str = "gh",
) -> LocalCorpusState:
    corpus = next(
        (item for item in catalog.corpora if item.source_id == source_id),
        None,
    )
    if corpus is None:
        raise RepoSearchError(
            "BLOCKED_ACCEPTED_CATALOG",
            f"source_id is not present in accepted catalog: {source_id}",
        )

    digest = accepted_catalog_sha256(catalog)
    try:
        return _ensure_one(
            catalog,
            corpus,
            repository_root=repository_root,
            cache_root=cache_root,
            gh_executable=gh_executable,
            catalog_sha256=digest,
        )
    except RebuildRequired as exc:
        raise RepoSearchError(
            "BLOCKED_REBUILD_REQUIRED",
            str(exc),
        ) from exc
    except ReleaseEvidenceInvalid as exc:
        raise RepoSearchError(
            "BLOCKED_RELEASE_EVIDENCE_INVALID",
            str(exc),
        ) from exc
    except RepoSearchError:
        raise
    except (OSError, subprocess.SubprocessError, TypeError, ValueError) as exc:
        raise RepoSearchError(
            "UNAVAILABLE_LOCAL_CACHE",
            str(exc),
        ) from exc


def ensure_local_catalog(
    catalog: AcceptedCatalog,
    *,
    repository_root: Path,
    cache_root: Path,
    gh_executable: str = "gh",
) -> tuple[tuple[LocalCorpusState, ...], tuple[UnavailableCorpus, ...]]:
    digest = accepted_catalog_sha256(catalog)
    states: list[LocalCorpusState] = []
    unavailable: list[UnavailableCorpus] = []
    for corpus in catalog.corpora:
        try:
            states.append(
                _ensure_one(
                    catalog,
                    corpus,
                    repository_root=repository_root,
                    cache_root=cache_root,
                    gh_executable=gh_executable,
                    catalog_sha256=digest,
                )
            )
        except RebuildRequired as exc:
            unavailable.append(
                UnavailableCorpus(
                    source_id=corpus.source_id,
                    code="REBUILD_REQUIRED",
                    message=str(exc),
                )
            )
        except ReleaseEvidenceInvalid as exc:
            unavailable.append(
                UnavailableCorpus(
                    source_id=corpus.source_id,
                    code="RELEASE_EVIDENCE_INVALID",
                    message=str(exc),
                )
            )
        except RepoSearchError as exc:
            unavailable.append(
                UnavailableCorpus(
                    source_id=corpus.source_id,
                    code=exc.code,
                    message=str(exc),
                )
            )
        except (OSError, subprocess.SubprocessError, TypeError, ValueError) as exc:
            unavailable.append(
                UnavailableCorpus(
                    source_id=corpus.source_id,
                    code="LOCAL_CACHE_UNAVAILABLE",
                    message=str(exc),
                )
            )
    return tuple(states), tuple(unavailable)
