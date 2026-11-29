"""Executable scenarios for default:helper/corpus-awareness."""
import unittest
from dataclasses import replace
from pathlib import Path

from theseus_repo_search.accepted_catalog import (
    accepted_catalog_sha256,
    load_accepted_catalog,
)
from theseus_repo_search.helper_corpus import reconcile_corpus, selectable_sources


class CorpusAwarenessTests(unittest.TestCase):
    def setUp(self):
        catalog = load_accepted_catalog(Path("producer/accepted-corpora.json"))
        self.entry = catalog.corpora[0]
        self.other = catalog.corpora[1]
        self.old = replace(catalog, corpora=(self.entry,))

    def test_ca01_current_selection(self):
        current = replace(self.old, corpora=(self.other,))
        self.assertEqual(selectable_sources(current), (self.other.source_id,))

    def test_ca02_unrelated_addition(self):
        current = replace(self.old, corpora=(self.entry, self.other))
        result = reconcile_corpus(self.old, current, self.entry.source_id)
        self.assertTrue(result.reuse_allowed)
        self.assertTrue(result.federation_stale)

    def test_ca02_removed_or_unknown(self):
        current = replace(self.old, corpora=(self.other,))
        self.assertFalse(reconcile_corpus(self.old, current, self.entry.source_id).reuse_allowed)
        self.assertFalse(reconcile_corpus(self.old, current, self.other.source_id).reuse_allowed)
        self.assertFalse(reconcile_corpus(self.old, current, "absent").reuse_allowed)

    def test_ca02_changed_pins(self):
        for field in ("artifact_identity", "fingerprint_sha256", "split_projection_sha256",
                      "release_tag", "source_descriptor", "receipt_asset", "package_asset",
                      "runner_config"):
            with self.subTest(field=field):
                value = "0" * 64 if field.endswith("sha256") or field == "artifact_identity" else "changed"
                self.assertNotEqual(getattr(self.entry, field), value)
                current = replace(self.old, corpora=(replace(self.entry, **{field: value}),))
                self.assertFalse(reconcile_corpus(self.old, current, self.entry.source_id).reuse_allowed)

    def test_ca02_changed_repository(self):
        current = replace(self.old, release_repository="other/repository")
        self.assertFalse(reconcile_corpus(self.old, current, self.entry.source_id).reuse_allowed)

    def test_ca03_order_is_not_drift_or_health(self):
        previous = replace(self.old, corpora=(self.entry, self.other))
        current = replace(previous, corpora=(self.other, self.entry))
        result = reconcile_corpus(previous, current, self.entry.source_id)
        self.assertTrue(result.reuse_allowed)
        self.assertFalse(result.federation_stale)
        self.assertEqual(result.previous_catalog_sha256, accepted_catalog_sha256(previous))
        self.assertEqual(result.current_catalog_sha256, accepted_catalog_sha256(current))
        self.assertEqual(result.availability, "NOT_CHECKED")

    def test_ca03_digests_survive_removal(self):
        current = replace(self.old, corpora=(self.other,))
        result = reconcile_corpus(self.old, current, self.entry.source_id)
        self.assertFalse(result.reuse_allowed)
        self.assertTrue(result.federation_stale)
        self.assertEqual(result.previous_catalog_sha256, accepted_catalog_sha256(self.old))
        self.assertEqual(result.current_catalog_sha256, accepted_catalog_sha256(current))
        self.assertEqual(result.availability, "NOT_CHECKED")
