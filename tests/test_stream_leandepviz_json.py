"""Offline exact-byte and fail-closed controls for the streaming extractor."""
import gzip
import hashlib
import io
import runpy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import diagnose_leandepviz_stack as diagnostic
from scripts import stream_leandepviz_json as stream
from scripts.adapt_leandepviz_exact_names import adapt_source

FIXTURE = Path(__file__).parent / "fixtures/leandepviz-streaming/Main.lean.gz"
SOURCE = adapt_source(gzip.decompress(FIXTURE.read_bytes()))


def digest(data):
    return hashlib.sha256(data).hexdigest()


class StreamingExtractorTests(unittest.TestCase):
    def test_exact_pinned_executable_bytes(self):
        self.assertEqual(digest(SOURCE), diagnostic.PIN)
        self.assertEqual(digest(diagnostic.instrument(SOURCE)),
                         "2b235746d9c30cc0b7896db86824223398eb043afc2ac78a0a50047cbacfd8f8")
        self.assertEqual(digest(stream.streaming(SOURCE)),
                         "3326a109067f64ba07d92791f8773c77574e0efbfe209387b025210edd0d1402")
        self.assertEqual(digest(stream.producer_candidate(SOURCE)),
                         "9402f151a88581edfa8a91bddb3288de95195a9ee3e688b52123b9ddaed1d823")

    def test_producer_does_not_change_traversal_or_row_fields(self):
        original = SOURCE.decode()
        candidate = stream.producer_candidate(SOURCE).decode()
        before = original.index("private def graphToJson")
        self.assertEqual(original[:before], candidate[:before])
        for start, end in (("    { name := nodeShortName n.name", " : NodeJson }"),
                           ("    { source := ppName e.source", " : EdgeJson }")):
            index = original.index(start)
            row = original[index:original.index(end, index) + len(end)]
            self.assertIn(row, candidate)
        self.assertNotIn("diagnosticMark", candidate)
        self.assertIn("writeGraphJson graph jsonPath", candidate)
        self.assertIn("for n in g.nodes do", candidate)
        self.assertIn("for e in g.edges do", candidate)

    def test_changed_bytes_fail_closed(self):
        for transform in (diagnostic.instrument, stream.streaming, stream.producer_candidate):
            with self.subTest(transform=transform.__name__), self.assertRaisesRegex(ValueError, "unexpected extractor bytes"):
                transform(SOURCE + b"\n")

    def test_missing_or_duplicate_instrumentation_anchor(self):
        anchor = b"  let hasSorry :=\n"
        for changed in (SOURCE.replace(anchor, b"  let other :=\n"), SOURCE + anchor):
            with (patch.object(diagnostic, "PIN", digest(changed)),
                  self.assertRaisesRegex(ValueError, "unexpected instrumentation anchor")):
                diagnostic.instrument(changed)

    def test_missing_producer_write_anchor(self):
        changed = SOURCE.replace(b"IO.FS.writeFile jsonPath json", b"IO.println json")
        with (patch.object(stream, "PIN", digest(changed)),
              self.assertRaisesRegex(ValueError, "unexpected producer serialization anchor")):
            stream.producer_candidate(changed)

    def test_missing_diagnostic_write_anchor(self):
        changed = diagnostic.instrument(SOURCE).replace(b'    diagnosticMark "JSON_START"', b'    diagnosticMark "OTHER"')
        with (patch.object(stream, "instrument", return_value=changed),
              self.assertRaisesRegex(ValueError, "unexpected JSON serialization anchor")):
            stream.streaming(SOURCE)

    def test_cli_streams_only_exact_output_and_rejects_path_arguments(self):
        for module, transform in ((diagnostic, diagnostic.instrument), (stream, stream.streaming)):
            path = str(Path(module.__file__))
            out = io.BytesIO()
            with (patch.object(sys, "argv", [path]),
                  patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(SOURCE))),
                  patch.object(sys, "stdout", io.TextIOWrapper(out))):
                runpy.run_path(path, run_name="__main__")
                self.assertEqual(out.getvalue(), transform(SOURCE))
            with (patch.object(sys, "argv", [path, "--output", "ignored"]),
                  self.assertRaisesRegex(SystemExit, "stdin")):
                runpy.run_path(path, run_name="__main__")
