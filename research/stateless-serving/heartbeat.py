"""Private scheduled Poincare diagnostic. No feedback or catalog mutation."""
import json
import os
import time
import uuid
from hashlib import sha256

from compact_trace import MAX_BYTES, put_attribute
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from preview_trace import DELIVERY, SERVICE, configured_sender
from runtime_layerbase import load_catalog

from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.turso_group_reader import TursoGroupReader
from theseus_repo_search.turso_query import verify_corpus_connection

SCHEDULE = "poincare-heartbeat"
SOURCE = "poincare-proof-endpoints"
PIN = "18cfe03363dbed559f00b79c97e3a82cb387c770c208c3b5751f129fa2ef3797"
QUERY = '"GaloisConnection" OR "monotone" OR "fixed" OR "point"'
SQL = ("SELECT s.id,bm25(sources_fts) AS rank FROM sources_fts "
       "JOIN sources s ON s.rowid=sources_fts.rowid WHERE sources_fts MATCH ? "
       "ORDER BY rank,s.source_path,s.source_start_line LIMIT 5")
EXPECTED = (
    ("src:PoincareLib/Geometry/RicciFlow/CanonicalNeighborhood/Ancient/Compact/Stability/Scalar/Jets.lean:207:223", -12.75469539321213),
    ("src:PoincareLib/Geometry/RicciFlow/Surgery/Induction/Noncollapse/Attainment/Gauge/GaugePartition.lean:53:80", -12.241808021459924),
    ("src:PoincareLib/AlgebraicTopology/FundamentalGroup/Subdivision/Dyadic.lean:59:75", -11.980171383547798),
    ("src:PoincareLib/Geometry/CurveShortening/Ramp/Approximation/Profile.lean:13:34", -10.895875877587862),
    ("src:PoincareLib/Geometry/RicciFlow/Compactness/Convergence/SpatialJets.lean:15:38", -10.844765445082958),
)


def valid_dispatch(headers):
    # This checks event shape, NOT authentication. The function must be private
    # at the Vercel platform trigger; never expose this handler as an HTTP route.
    return (headers.get("ce-specversion") == "1.0"
            and headers.get("ce-type") == "com.vercel.schedule.v1beta"
            and headers.get("ce-vssschedulename") == SCHEDULE
            and headers.get("ce-vssnamespace") == "default"
            and 0 < len(headers.get("ce-id", "")) <= 256)


def run_controls(conn):
    result = []
    for name in ("first", "repeat"):
        start = time.monotonic_ns()
        try:
            rows = conn.execute(SQL, (QUERY,)).fetchall()
            status = "PASS" if tuple(rows) == EXPECTED else "MISMATCH"
        except RepoSearchError:
            status = "UNAVAILABLE"
        result.append({"sample": name, "status": status,
                       "elapsed_ms": (time.monotonic_ns() - start) // 1_000_000})
    return result


def probe():
    catalog = load_catalog()
    item = next((i for i in catalog.corpora if i.source_id == SOURCE), None)
    if item is None or item.artifact_identity != PIN:
        raise RepoSearchError("BLOCKED_HEARTBEAT_PIN", "control generation changed")
    reader = TursoGroupReader(catalog, hostname_suffix="-saymondzen.aws-eu-central-1.turso.io",
                             token=os.environ.get("REPO_SEARCH_TURSO_READ_TOKEN", ""))
    return run_controls(verify_corpus_connection(item, reader(item)))


def execute_heartbeat(execution_id):
    started = time.time_ns()
    mono = time.monotonic_ns()
    trace = uuid.uuid4()
    try:
        samples = probe()
        status = "PASS" if all(s["status"] == "PASS" for s in samples) else "DEGRADED"
    except RepoSearchError as exc:
        samples = []
        status = "BLOCKED" if exc.code.startswith("BLOCKED_") else "UNAVAILABLE"
    elapsed = time.monotonic_ns() - mono
    receipt = {"status": status, "source_id": SOURCE, "trace_id": trace.hex,
               "execution_sha256": sha256(execution_id.encode()).hexdigest(),
               "elapsed_ms": elapsed // 1_000_000, "samples": samples}
    request = ExportTraceServiceRequest()
    resource = request.resource_spans.add()
    put_attribute(resource.resource, "service.name", SERVICE)
    span = resource.scope_spans.add().spans.add(
        trace_id=trace.bytes, span_id=os.urandom(8), name="repo_search.heartbeat",
        kind=1, start_time_unix_nano=started, end_time_unix_nano=started + elapsed)
    for key in ("status", "source_id", "elapsed_ms", "execution_sha256"):
        put_attribute(span, "repo_search.heartbeat." + key, receipt[key])
    for sample in samples:
        for key in ("status", "elapsed_ms"):
            put_attribute(span, "repo_search.heartbeat." + sample["sample"] + "." + key, sample[key])
    if status != "PASS":
        span.status.code = 2
    sender = configured_sender()
    delivery = "NOT_CONFIGURED"
    if sender:
        delivery = "UNKNOWN"
        try:
            if request.ByteSize() <= MAX_BYTES:
                observed = sender(request.SerializeToString(deterministic=True)).get("delivery")
                if observed in DELIVERY:
                    delivery = observed
        except (ValueError, OSError, TypeError, AttributeError):
            pass
    receipt["telemetry_status"] = delivery
    print(json.dumps(receipt, sort_keys=True), flush=True)
    return receipt
