"""One-request OTLP projection; no networking or secret material."""
import unittest

from compact_trace import build_request

TRACE = "0x" + "1" * 32
ROOT = "0x" + "2" * 16
CLI = "0x" + "3" * 16
REF = "4" * 32


def span(name, sid, parent, attrs=None, error=False):
    return {"name": name, "context": {"trace_id": TRACE, "span_id": sid},
            "parent_id": parent, "start_time": "2026-12-02T10:00:00.123456789Z",
            "end_time": "2026-12-02T10:00:01.123456789Z",
            "status": {"status_code": "ERROR" if error else "UNSET"},
            "attributes": {"repo_search.request_ref": REF, **(attrs or {})}}


def fixture():
    root = span("repo_search.request", ROOT, None, {
        "repo_search.operation": "discover", "repo_search.status": "DEGRADED",
        "repo_search.stage_summary": '{"turso.query":{"calls":462,"errors":10,"duration_ns":5000000}}',
        "repo_search.query": "PRIVATE_QUERY", "repo_search.notes": "PRIVATE_NOTE"})
    cli = span("repo_search.cli", CLI, ROOT)
    children = [span("repo_search.backend.turso.query", "0x" + format(100+i, "016x"),
                     CLI, {"repo_search.outcome": "ERROR" if i < 10 else "OK",
                           "repo_search.sql": "PRIVATE_SQL"}, i < 10) for i in range(462)]
    return [*children, cli, root]


class CompactTests(unittest.TestCase):
    def test_exact_identity_times_and_bounded_selection(self):
        request, receipt = build_request(fixture(), REF)
        spans = request.resource_spans[0].scope_spans[0].spans
        self.assertEqual(len(spans), 10)
        self.assertEqual(receipt["observed_spans"], 464)
        self.assertEqual(receipt["omitted_spans"], 454)
        self.assertEqual(spans[0].trace_id.hex(), TRACE[2:])
        self.assertEqual(spans[0].span_id.hex(), ROOT[2:])
        self.assertEqual(spans[1].parent_span_id.hex(), ROOT[2:])
        self.assertEqual(spans[0].end_time_unix_nano - spans[0].start_time_unix_nano, 1_000_000_000)
        self.assertEqual(spans[0].start_time_unix_nano % 1_000_000_000, 123456789)
        self.assertTrue(all(x.parent_span_id.hex() == CLI[2:] for x in spans[2:]))
        self.assertNotIn(b"PRIVATE", request.SerializeToString())
        self.assertEqual(request.SerializeToString(), build_request(fixture(), REF)[0].SerializeToString())

    def test_bad_identity_or_parent_fails_closed(self):
        for mutate in (lambda xs: xs[-1]["context"].update(trace_id="bad"),
                       lambda xs: xs[-2].update(parent_id=None),
                       lambda xs: xs[0]["context"].update(span_id=ROOT),
                       lambda xs: xs[0].update(parent_id=ROOT)):
            xs = fixture()
            mutate(xs)
            with self.assertRaises(ValueError):
                build_request(xs, REF)

    def test_untrusted_aggregate_and_attribute_values_rejected(self):
        xs = fixture()
        xs[-1]["attributes"]["repo_search.stage_summary"] = '{"turso.query":{"calls":2,"errors":0,"duration_ns":3,"private":"PRIVATE"}}'
        with self.assertRaises(ValueError):
            build_request(xs, REF)
        xs = fixture()
        xs[-1]["attributes"]["repo_search.status"] = "PRIVATE"
        with self.assertRaises(ValueError):
            build_request(xs, REF)

    def test_missing_root_or_cli_rejected(self):
        for xs in (fixture()[:-1], fixture()[:-2]+fixture()[-1:]):
            with self.assertRaises(ValueError):
                build_request(xs, REF)

    def test_cli_must_contain_backend_time_and_status_must_agree(self):
        xs = fixture()
        xs[-2]["start_time"] = "2026-12-02T10:00:00.223456789Z"
        with self.assertRaises(ValueError):
            build_request(xs, REF)
        xs = fixture()
        xs[0]["status"]["status_code"] = "UNSET"
        with self.assertRaises(ValueError):
            build_request(xs, REF)


    def test_reserve_route_enum(self):
        xs = fixture()
        xs[-1]["attributes"]["repo_search.lexical_route"] = "gce-reserve"
        request, _ = build_request(xs, REF)
        self.assertIn(b"gce-reserve", request.SerializeToString())
        xs[-1]["attributes"]["repo_search.lexical_route"] = "untrusted"
        with self.assertRaises(ValueError):
            build_request(xs, REF)
