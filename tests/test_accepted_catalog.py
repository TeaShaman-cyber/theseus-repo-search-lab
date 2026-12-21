import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from theseus_repo_search.accepted_catalog import (
    accepted_catalog_sha256,
    load_accepted_catalog,
)

EXPECTED_SOURCE_IDS = {
    "annals-challenge-marton",
    "annals-challenge-full",
    "formal-conjectures-navier-stokes",
    "formal-conjectures-poincare-statement",
    "formal-conjectures-rh-equivalents",
    "formal-conjectures-bsd",
    "formal-conjectures-p-vs-np",
    "formal-conjectures-zeta-moments",
    "formal-conjectures-zeta-zeros",
    "formal-conjectures-riemann",
    "imperial-flt-partial",
    "lentil",
    "veil",
    "mathlib-order",
    "mathlib-foundations",
    "mathlib-analysis",
    "nikolaou-proof-space",
    "theseus-digamma",
    "openai-euler",
    "openai-extended-riemann-hypothesis",
    "openai-edit-distance",
    "openai-ten-proofs-sphere-packing",
    "openai-ten-proofs-permanent",
    "openai-prime-gaps-186",
    "openai-matrix-exponent",
    "openai-ten-proofs-connes-rigidity",
    "openai-ten-proofs-gap-cvp",
    "openai-ten-proofs-quantum-repetition",
    "openai-ten-proofs-compactness-degeneracy",
    "openai-ten-proofs-ehrhart",
    "openai-ten-proofs-metric-codes",
    "openai-ten-proofs-non-sofic",
    "anthropic-3sum-apsp",
    "anthropic-eth",
    "poincare-proof-endpoints",
    "fixing-the-fixpoint",
    "provenance-lean",
    "clrs-lean",
    "anthropic-fermats-last-theorem",
    "anthropic-vp-vnp",
    "decreasing-diagrams-complete",
    "leanprover-community-con-nf",
    "leanprover-community-flt-regular",
    "leanprover-community-riemann-readable",
    "openai-cdc-lean",
    "openai-long-gaps",
    "openai-navier-stokes",
    "openai-ten-proofs-multicolor",
    "sphere-eversion-main",
    "teorth-pfr",
    "zeta23",
    "statlean-conformal",
    "statlean-mixing",
    "exchangeability-martingale",
    "radix-memory",
    "lnsym-memory",
    "bignum-memory",
}


def _entry(source_id="annals-challenge-marton", **overrides):
    entry = {
        "source_id": source_id,
        "release_tag": f"accepted-artifact/{source_id}/0123456789abcdef",
        "package_asset": "accepted-artifact.tar.gz",
        "receipt_asset": "release-receipt.json",
        "source_descriptor": f"producer/sources/{source_id}.json",
        "artifact_identity": "1" * 64,
        "fingerprint_sha256": "2" * 64,
    }
    entry.update(overrides)
    return entry


def _payload(corpora=None, **overrides):
    payload = {
        "schema": "theseus.repo-search.accepted-catalog.v1",
        "release_repository": "TeaShaman-cyber/theseus-repo-search-lab",
        "corpora": [_entry()] if corpora is None else corpora,
    }
    payload.update(overrides)
    return payload


class AcceptedCatalogTests(unittest.TestCase):
    def _load(self, payload):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "catalog.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            return load_accepted_catalog(path)

    def test_rejects_wrong_schema_and_unknown_fields(self):
        cases = [
            _payload(schema="theseus.repo-search.accepted-catalog.v2"),
            _payload(extra=True),
            _payload(corpora=[_entry(extra=True)]),
        ]
        for payload in cases:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self._load(payload)

    def test_rejects_bad_hex_descriptor_paths_and_line_breaks(self):
        cases = [
            _payload(corpora=[_entry(artifact_identity="A" * 64)]),
            _payload(corpora=[_entry(fingerprint_sha256="f" * 63)]),
            _payload(corpora=[_entry(source_descriptor="/tmp/source.json")]),
            _payload(corpora=[_entry(source_descriptor="producer/sources/../evil.json")]),
            _payload(corpora=[_entry(source_descriptor="producer/other/source.json")]),
            _payload(corpora=[_entry(release_tag="tag\nnext")]),
            _payload(corpora=[_entry(package_asset="archive.tar.gz\rspoof")]),
            _payload(release_repository="TeaShaman-cyber/repo\nother"),
        ]
        for payload in cases:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self._load(payload)

    def test_rejects_duplicate_json_object_keys(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "catalog.json"
            path.write_text(
                '{"schema":"theseus.repo-search.accepted-catalog.v1",'
                '"schema":"theseus.repo-search.accepted-catalog.v1",'
                '"release_repository":"TeaShaman-cyber/theseus-repo-search-lab",'
                '"corpora":[{'
                '"source_id":"annals-challenge-marton",'
                '"release_tag":"tag-a",'
                '"package_asset":"accepted-artifact.tar.gz",'
                '"receipt_asset":"release-receipt.json",'
                '"source_descriptor":"producer/sources/annals-challenge-marton.json",'
                '"artifact_identity":"' + ('1' * 64) + '",'
                '"fingerprint_sha256":"' + ('2' * 64) + '"}]}'
                ,
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "duplicate JSON object key: schema"):
                load_accepted_catalog(path)

    def test_rejects_duplicate_identity_keys(self):
        base = _entry("a")
        cases = [
            [base, _entry("a", release_tag="tag-b", artifact_identity="3" * 64)],
            [base, _entry("b", release_tag=base["release_tag"], artifact_identity="3" * 64)],
            [base, _entry("b", release_tag="tag-b", artifact_identity=base["artifact_identity"])],
        ]
        for corpora in cases:
            with self.subTest(corpora=corpora), self.assertRaises(ValueError):
                self._load(_payload(corpora=corpora))

    def test_digest_is_canonical_across_key_and_corpus_order(self):
        a = _entry("a", release_tag="tag-a", artifact_identity="a" * 64)
        b = _entry("b", release_tag="tag-b", artifact_identity="b" * 64)
        left = self._load(_payload(corpora=[a, b]))
        reversed_keys = [dict(reversed(list(item.items()))) for item in (b, a)]
        right_payload = {
            "corpora": reversed_keys,
            "release_repository": "TeaShaman-cyber/theseus-repo-search-lab",
            "schema": "theseus.repo-search.accepted-catalog.v1",
        }
        right = self._load(right_payload)
        self.assertEqual(accepted_catalog_sha256(left), accepted_catalog_sha256(right))

    def test_explicit_runner_pin_and_legacy_digest(self):
        legacy = _payload()
        expected = sha256(json.dumps(legacy, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(accepted_catalog_sha256(self._load(legacy)), expected)
        selected = self._load(_payload(corpora=[_entry(runner_config="producer/runners/adapted.json")]))
        self.assertEqual(selected.corpora[0].runner_config, "producer/runners/adapted.json")
        self.assertNotEqual(accepted_catalog_sha256(selected), expected)

    def test_rejects_untrusted_runner_path(self):
        for path in ("/tmp/a.json", "producer/runners/../runner.json",
                     "producer/runners/a/other.json", "producer/sources/a.json", None):
            with self.subTest(path=path), self.assertRaises((ValueError, TypeError)):
                self._load(_payload(corpora=[_entry(runner_config=path)]))

    def test_repository_catalog_has_exact_sorted_sources(self):
        path = Path(__file__).resolve().parents[1] / "producer" / "accepted-corpora.json"
        catalog = load_accepted_catalog(path)
        source_ids = [entry.source_id for entry in catalog.corpora]
        self.assertEqual(set(source_ids), EXPECTED_SOURCE_IDS)
        self.assertEqual(source_ids, sorted(source_ids))
        self.assertEqual(len(source_ids), 57)


if __name__ == "__main__":
    unittest.main()
