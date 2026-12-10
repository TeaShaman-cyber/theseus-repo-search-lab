"""Public placement metadata is not a deployment or credential map."""
import unittest
from dataclasses import replace

from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.shard_routes import parse_published_routes

ITEM = AcceptedCorpus("sample", "tag", "asset", "receipt", "descriptor",
                      "a"*64, "b"*64, split_projection_sha256="c"*64)
SECOND = replace(ITEM, source_id="second", artifact_identity="d"*64)
CATALOG = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1",
                          "owner/repo", (ITEM, SECOND))


def route(item, shard="shard-01", generation="e"*64):
    return {"source_id": item.source_id, "artifact_identity": item.artifact_identity,
            "split_pin": item.split_projection_sha256, "generation_id": generation,
            "shard_id": shard}


def document(*routes):
    return {"schema": "theseus.repo-search.published-routes.v1", "routes": list(routes)}


class PublishedRoutingTests(unittest.TestCase):
    def test_new_route_becomes_visible_only_in_new_snapshot(self):
        first = parse_published_routes(CATALOG, document(route(ITEM)))
        expanded = parse_published_routes(CATALOG, document(
            route(ITEM), route(SECOND, "shard-02")))
        self.assertEqual(set(first), {"sample"})
        self.assertEqual(expanded["second"].shard_id, "shard-02")
        self.assertEqual(expanded["second"].generation_id, "e"*64)
        with self.assertRaises(TypeError):
            first["second"] = expanded["second"]

    def test_stale_route_is_not_current_and_other_route_survives(self):
        updated = replace(ITEM, artifact_identity="f"*64)
        new_catalog = replace(CATALOG, corpora=(updated, SECOND))
        observed = parse_published_routes(new_catalog, document(
            route(ITEM), route(SECOND, "shard-02")))
        self.assertEqual(set(observed), {"second"})

    def test_duplicate_source_assignment_never_chooses_arbitrarily(self):
        for other in (route(ITEM), route(ITEM, "shard-02")):
            with self.assertRaises(ValueError):
                parse_published_routes(CATALOG, document(route(ITEM), other))

    def test_closed_shape_and_invalid_identity(self):
        for bad in (
            {**route(ITEM), "database_url": "fixture"},
            {**route(ITEM), "shard_id": "https://fixture.invalid"},
            {**route(ITEM), "generation_id": "bad"},
            {**route(ITEM), "split_pin": None},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_published_routes(CATALOG, document(bad))

    def test_route_count_and_text_bounds(self):
        many = [
            {"source_id": f"unaccepted-{i}", "artifact_identity": "a"*64,
             "split_pin": "b"*64, "generation_id": "c"*64, "shard_id": "shard-01"}
            for i in range(1025)
        ]
        with self.assertRaises(ValueError):
            parse_published_routes(CATALOG, document(*many))
        with self.assertRaises(ValueError):
            parse_published_routes(CATALOG, document({
                **route(ITEM), "source_id": "x"*257,
            }))

    def test_split_pin_mismatch_alone_omits_route(self):
        stale = {**route(ITEM), "split_pin": "d"*64}
        observed = parse_published_routes(CATALOG, document(stale))
        self.assertNotIn("sample", observed)
