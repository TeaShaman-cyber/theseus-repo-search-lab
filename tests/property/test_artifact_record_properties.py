"""Generated single-field corruption of the portable artifact manifest."""
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import given, settings
from hypothesis import strategies as st

from tests.test_artifact import write_sample, write_v2_archive_fixture
from theseus_repo_search.artifact import load_artifact
from theseus_repo_search.model import ArtifactManifest, ArtifactManifestV2

PROPERTY_SETTINGS = settings(max_examples=200, deadline=None, derandomize=True, database=None)
JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=12),
    lambda child: st.lists(child, max_size=3) | st.dictionaries(st.text(max_size=8), child, max_size=3),
    max_leaves=6,
)
OBJECT_PATHS = ((), ("source",), ("producer",), ("scope",), ("members",), ("counts",),
                ("members", "nodes"), ("members", "edges"), ("members", "sources"),
                ("members", "authority_receipt"))


def fixture(archive):
    with TemporaryDirectory() as d:
        p = Path(d)
        (write_v2_archive_fixture if archive else write_sample)(p)
        return load_artifact(p)[0].to_dict()


class ArtifactRecordProperties(unittest.TestCase):
    @PROPERTY_SETTINGS
    @given(st.booleans(), st.sampled_from(OBJECT_PATHS), JSON)
    def test_unknown_fields_are_never_silently_accepted(self, archive, path, value):
        original = fixture(archive)
        candidate = deepcopy(original)
        target = candidate
        for key in path:
            target = target[key]
        target["unrecognized_property"] = value
        parser = ArtifactManifestV2 if archive else ArtifactManifest
        with self.assertRaises((ValueError, TypeError, KeyError)):
            parser.from_dict(candidate)

    @PROPERTY_SETTINGS
    @given(st.booleans(), st.sampled_from(OBJECT_PATHS), st.data())
    def test_removing_required_field_fails(self, archive, path, data):
        candidate = fixture(archive)
        target = candidate
        for key in path:
            target = target[key]
        optional = {"exclude_source_prefixes"} if path == ("scope",) else {"authority_receipt"} if path == ("members",) else set()
        key = data.draw(st.sampled_from(sorted(set(target) - optional)))
        del target[key]
        parser = ArtifactManifestV2 if archive else ArtifactManifest
        with self.assertRaises((ValueError, TypeError, KeyError)):
            parser.from_dict(candidate)
