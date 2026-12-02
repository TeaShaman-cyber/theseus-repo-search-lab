"""Deployment configuration tests, no network or credentials."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from runtime_federation import configured_federation
from theseus_repo_search.accepted_catalog import AcceptedCatalog, AcceptedCorpus
from theseus_repo_search.errors import RepoSearchError

ITEM = AcceptedCorpus("sample", "tag", "asset", "receipt", "descriptor",
                      "a"*64, "b"*64, split_projection_sha256="c"*64)
CATALOG = AcceptedCatalog("theseus.repo-search.accepted-catalog.v1","owner/repo",(ITEM,))


class RuntimeTests(unittest.TestCase):
    def test_absent_bundle_keeps_old_canary(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(configured_federation(Path(tmp),{}))

    def test_missing_reader_explicit_unavailable_without_io(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"graphs").mkdir()
            with patch("runtime_federation.load_accepted_catalog",return_value=CATALOG), \
                 patch("runtime_federation.GraphBundle"), patch("runtime_federation.TursoGroupReader") as reader:
                fed=configured_federation(root,{})
                result=fed.query("search","fixture",None,5,"evidence",False,2,30,False)
            self.assertEqual(result["status"],"UNAVAILABLE")
            self.assertEqual(result["unavailable"][0]["code"],"UNAVAILABLE_TURSO_AUTH")
            reader.assert_not_called()

    def test_only_fixed_reader_target_from_runtime_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"graphs").mkdir()
            with patch("runtime_federation.load_accepted_catalog",return_value=CATALOG), \
                 patch("runtime_federation.GraphBundle"), patch("runtime_federation.TursoGroupReader") as reader:
                fed=configured_federation(root,{"REPO_SEARCH_TURSO_READ_TOKEN":"synthetic"})
                reader.assert_called_once_with(CATALOG,hostname_suffix="-saymondzen.aws-eu-central-1.turso.io",token="synthetic")
                self.assertIs(fed.reader,reader.return_value)
                with self.assertRaisesRegex(RepoSearchError,"graph reader not configured"):
                    fed.graph_client()
