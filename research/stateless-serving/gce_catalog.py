"""Authenticated catalog-wide lexical transport using the shared search result."""
from __future__ import annotations

import json
import math
import re
import urllib.request
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, fields
from pathlib import Path, PurePosixPath

from theseus_repo_search.accepted_catalog import accepted_catalog_sha256
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.json_contract import require_fields, strict_json_loads
from theseus_repo_search.model import EvidenceGrade, source_authority_from_dict
from theseus_repo_search.multicorpus import (
    MultiCorpusHit,
    MultiCorpusResult,
    UnavailableCorpus,
)
from theseus_repo_search.reserve_contract import query_allowed
from theseus_repo_search.retrieval import SearchHit
from theseus_repo_search.shard_routes import parse_published_routes

SCHEMA = "theseus.repo-search.gce-catalog-routes.v1"
CATALOG_HEADER = "X-Repo-Search-Catalog"
OPTIONS = {"source_id", "query", "limit", "mode", "grouped", "prefer_graph", "ranking", "snapshot_budget"}
ENDPOINT = "https://theseus-repo-reserve.taila635.ts.net/v2/search"


def invalid():
    return RepoSearchError("UNAVAILABLE_RESERVE_RESPONSE", "GCE catalog response contract differs")


def routes_for(catalog, document=None):
    """Bind the independently accepted generation and source provenance."""
    try:
        if document is None:
            document = strict_json_loads(Path(__file__).with_name("gce_catalog_routes.json").read_text())
        obj = require_fields(document, "GCE routes", {"schema", "routes"})
        if obj["schema"] != SCHEMA or not isinstance(obj["routes"], list):
            raise ValueError("invalid route catalog")
        authorities = {}
        raw_routes = []
        for raw in obj["routes"]:
            row = require_fields(raw, "GCE route", {
                "source_id", "artifact_identity", "split_pin", "generation_id", "shard_id", "authority",
            })
            if row["shard_id"] != "shard-01":
                raise ValueError("GCE route is not local")
            authority = row["authority"]
            if not isinstance(authority, dict):
                raise TypeError("invalid source authority")
            parsed = source_authority_from_dict(authority)
            expected = {"kind": parsed.kind, **asdict(parsed)}
            if authority != expected:
                raise ValueError("invalid authority shape")
            pattern = r"[a-f0-9]{40}" if parsed.kind == "git" else r"[a-f0-9]{64}"
            if not re.fullmatch(pattern, parsed.source_revision):
                raise ValueError("invalid source revision")
            authorities[row["source_id"]] = parsed
            raw_routes.append({k: v for k, v in row.items() if k != "authority"})
        pins = parse_published_routes(catalog, {
            "schema": "theseus.repo-search.published-routes.v1", "routes": raw_routes,
        })
        if set(pins) != {item.source_id for item in catalog.corpora}:
            raise ValueError("GCE route catalog incomplete or stale")
        return {source: (route, authorities[source]) for source, route in pins.items()}
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "invalid GCE route catalog") from exc


def request_options(catalog, raw):
    if not isinstance(raw, dict) or set(raw) != OPTIONS:
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "invalid GCE catalog request shape")
    source = raw["source_id"]
    if source is not None and (not isinstance(source, str)
                               or source not in {i.source_id for i in catalog.corpora}):
        raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "source not in accepted catalog")
    mode, limit, ranking, snapshot = raw["mode"], raw["limit"], raw["ranking"], raw["snapshot_budget"]
    if (not query_allowed(raw["query"]) or type(limit) is not int or not 1 <= limit <= 50
            or mode not in ("evidence", "discovery")
            or type(raw["grouped"]) is not bool or type(raw["prefer_graph"]) is not bool
            or ranking not in ("local-rank", "coverage")
            or (ranking == "coverage" and mode != "discovery")
            or (snapshot is not None and (type(snapshot) is not int or not 1 <= snapshot <= 50))):
        raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "invalid GCE catalog query bounds")
    return raw


def _sequence(value):
    if not isinstance(value, (list, tuple)):
        raise TypeError("invalid sequence")
    return value


def _text_or_none(value):
    return value is None or isinstance(value, str)


def _line_or_none(value):
    return value is None or type(value) is int and value >= 1


def _hit(row, routes, generations, mode):
    if not isinstance(row, dict) or set(row) != {f.name for f in fields(MultiCorpusHit)}:
        raise ValueError("invalid hit shape")
    source, rank, raw = row["source_id"], row["local_rank"], row["hit"]
    if source not in generations or type(rank) is not int or not 1 <= rank <= 50:
        raise ValueError("invalid hit placement")
    if not isinstance(raw, dict) or set(raw) != {f.name for f in fields(SearchHit)}:
        raise ValueError("invalid source hit shape")
    _, authority = routes[source]
    expected_authority = None if authority.kind == "git" else {"kind": authority.kind, **asdict(authority)}
    if (raw["source_kind"] != authority.kind or raw["source_revision"] != authority.source_revision
            or raw["source_authority"] != expected_authority
            or raw["created_from_authoritative_source"] is not True
            or raw["evidence_grade"] != EvidenceGrade.LEXICAL_HIT or raw["query_mode"] != mode
            or raw["match_mode"] not in ("exact", "single_term", "all_terms", "any_terms")
            or (mode == "evidence" and raw["match_mode"] == "any_terms")
            or type(raw["score"]) not in (int, float) or not math.isfinite(raw["score"])):
        raise ValueError("invalid lexical provenance")
    for key in ("declaration_id", "declaration_hint", "source_path", "source_row_id", "text"):
        if not _text_or_none(raw[key]):
            raise ValueError("invalid source field")
    name = raw["declaration_id"] or raw["source_row_id"]
    if not name or row["candidate_id"] != source + "::" + name:
        raise ValueError("invalid candidate identity")
    path, start, end = raw["source_path"], raw["source_start_line"], raw["source_end_line"]
    if (path is not None and (not path or "\x00" in path or PurePosixPath(path).is_absolute()
                              or ".." in PurePosixPath(path).parts)
            or not _line_or_none(start) or not _line_or_none(end)
            or (start is not None and end is not None and end < start)):
        raise ValueError("invalid source location")
    return MultiCorpusHit(row["candidate_id"], source, rank,
                          SearchHit(**{**raw, "evidence_grade": EvidenceGrade.LEXICAL_HIT}))


def _unavailable(raw):
    if not isinstance(raw, dict) or set(raw) != {f.name for f in fields(UnavailableCorpus)}:
        raise ValueError("invalid unavailable shape")
    if (not isinstance(raw["source_id"], str) or not isinstance(raw["code"], str)
            or not re.fullmatch(r"[A-Z][A-Z0-9_]{1,95}", raw["code"])
            or not isinstance(raw["message"], str)):
        raise ValueError("invalid unavailable receipt")
    for key in ("transport_class", "failure_stage"):
        if not _text_or_none(raw[key]):
            raise ValueError("invalid failure class")
    for key in ("http_status", "elapsed_ms", "stage_elapsed_ms"):
        if raw[key] is not None and (type(raw[key]) is not int or raw[key] < 0):
            raise ValueError("invalid failure measurement")
    return UnavailableCorpus(**raw)


def decode_result(catalog, routes, options, payload):
    """Preserve the existing typed result; never reinterpret an outage as a miss."""
    try:
        obj = require_fields(payload, "GCE response", {"options", "generations", "result"})
        if obj["options"] != options or not isinstance(obj["generations"], dict):
            raise ValueError("request echo differs")
        generations = obj["generations"]
        raw = obj["result"]
        if not isinstance(raw, dict) or set(raw) != {f.name for f in fields(MultiCorpusResult)}:
            raise ValueError("invalid result shape")
        if raw["catalog_sha256"] != accepted_catalog_sha256(catalog) or raw["lexical_retry"] is not None:
            raise ValueError("result catalog or retry contract differs")
        unavailable = tuple(_unavailable(x) for x in _sequence(raw["unavailable_corpora"]))
        selected = {i.source_id for i in catalog.corpora
                    if options["source_id"] is None or i.source_id == options["source_id"]}
        missing = {x.source_id for x in unavailable}
        if (len(missing) != len(unavailable) or not missing <= selected
                or set(generations) != selected - missing
                or type(raw["searched_corpora"]) is not int or raw["searched_corpora"] != len(generations)):
            raise ValueError("coverage differs")
        if any(routes[name][0].generation_id != identity for name, identity in generations.items()):
            raise ValueError("generation differs")
        hits = tuple(_hit(x, routes, generations, options["mode"]) for x in _sequence(raw["hits"]))
        max_hits = (options["limit"] if options["snapshot_budget"] is None
                    else options["snapshot_budget"] * len(selected))
        if len(hits) > max_hits:
            raise ValueError("too many hits")
        if options["grouped"] != (raw["groups"] is not None):
            raise ValueError("grouping differs")
        groups = (None if raw["groups"] is None else tuple(
            tuple(_hit(x, routes, generations, options["mode"]) for x in _sequence(group))
            for group in _sequence(raw["groups"])))
        if groups is not None and (len(groups) != len(hits)
                                   or any(hit not in group for hit, group in zip(hits, groups, strict=True))):
            raise ValueError("group representative differs")
        for key in ("candidate_count", "group_count"):
            if type(raw[key]) is not int or raw[key] < 0:
                raise ValueError("invalid grouping count")
        expected_ranking = (options["ranking"] if options["ranking"] == "coverage"
                            or options["snapshot_budget"] is not None else None)
        if raw["ranking"] != expected_ranking:
            raise ValueError("ranking differs")
        if raw["candidate_limit_per_corpus"] is not None and (
                type(raw["candidate_limit_per_corpus"]) is not int
                or not 1 <= raw["candidate_limit_per_corpus"] <= 50):
            raise ValueError("candidate limit differs")
        return MultiCorpusResult(**{**raw, "hits": hits, "groups": groups,
                                    "unavailable_corpora": unavailable})
    except (TypeError, ValueError, KeyError, OverflowError) as exc:
        raise invalid() from exc


def encode_result(result, options, receipt):
    if receipt["status"] != "COMPLETE":
        raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "GCE read generations not observed")
    generations = {}
    for row in receipt["attempts"]:
        if row["outcome"] == "OK" and row["stage"] == "QUERY":
            source, identity = row["source_id"], row["generation_id"]
            if source in generations:
                raise RepoSearchError("BLOCKED_PROJECTION_INTEGRITY", "ambiguous GCE read generation")
            generations[source] = identity
    return {"options": options, "generations": generations, "result": asdict(result)}


def _read(request, *, budget=26):
    from runtime_reserve import request_json

    return request_json(request, budget=budget)


class CatalogReader:
    """One HTTP request for the entire search, not 56 remote calls."""

    def __init__(self, catalog, routes, token, *, read=_read):
        self.catalog, self.routes, self.token, self.read = catalog, routes, token, read

    def search_catalog(self, catalog, *, query, limit=20, mode="discovery", source_id=None,
                       grouped=False, prefer_graph=False, ranking="local-rank", snapshot_budget=None):
        if catalog != self.catalog:
            raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "reader catalog snapshot differs")
        options = request_options(catalog, {
            "query": query, "limit": limit, "mode": mode, "source_id": source_id,
            "grouped": grouped, "prefer_graph": prefer_graph, "ranking": ranking,
            "snapshot_budget": snapshot_budget,
        })
        if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", self.token):
            raise RepoSearchError("UNAVAILABLE_RESERVE_AUTH", "GCE catalog reader not configured")
        request = urllib.request.Request(
            ENDPOINT, data=json.dumps(options).encode(), method="POST",
            headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json",
                     "Accept": "application/json", CATALOG_HEADER: accepted_catalog_sha256(catalog)},
        )
        return decode_result(catalog, self.routes, options, self.read(request))

    @contextmanager
    def open(self, item):
        from gce_lookup import LookupReader

        if item not in self.catalog.corpora:
            raise RepoSearchError("BLOCKED_ACCEPTED_CATALOG", "GCE context source differs")
        from runtime_reserve import request_session

        # A supplied reader is an explicit test/operator transport.
        with (request_session() if self.read is _read else nullcontext(self.read)) as read:
            yield LookupReader(self.catalog, self.routes, item.source_id, self.token, read)


def configured_catalog_reader(catalog, env):
    return CatalogReader(catalog, routes_for(catalog), env.get("REPO_SEARCH_RESERVE_TOKEN", ""))
