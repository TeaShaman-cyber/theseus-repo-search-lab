"""Bounded observed spans for in-process prepared queries, not CLI traces."""
import logging
import os
import re
import time
import uuid

from compact_trace import ATTR, MAX_BYTES, put_attribute, safe_attributes
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from otlp_export import KEYRING_HOST, KEYRING_INSTANCE, basic_auth, send_https

from theseus_repo_search.gce_timing import TRACE_FIELDS

SERVICE = "theseus-repo-search-mcp-preview"
DELIVERY = {"ACCEPTED_NOT_VERIFIED","ACCEPTED_WITH_WARNING_NOT_VERIFIED","PARTIAL","REJECTED","UNKNOWN"}


class PreviewTrace:
    def __init__(self):
        self.trace_id=uuid.uuid4().hex
        self.start_ns=time.time_ns()
        self.start_monotonic=time.monotonic_ns()

    def stamp(self):
        return self.start_ns + max(0,time.monotonic_ns()-self.start_monotonic)

    def payload(self, record, query_end, journal_start, journal_end, journal_status):
        ref=record["request_ref"]
        request=ExportTraceServiceRequest()
        resource=request.resource_spans.add()
        put_attribute(resource.resource,"service.name",SERVICE)
        put_attribute(resource.resource,"deployment.environment.name","research-preview")
        scope=resource.scope_spans.add()
        runtime=record["runtime"]
        prepared=runtime=="prepared-split-preview"
        scope.scope.name="theseus.repo-search.prepared.v1" if prepared else "theseus.repo-search.federated.v1"
        root_id=os.urandom(8)
        attributes={ATTR+key:record[key] for key in
            ("operation","status","lexical_route","cli_revision","catalog_sha256","artifact_identity","elapsed_ms","hits",
             "searched_corpora","unavailable_corpora","graph_skipped","context_skipped",
             "gce_search_calls","gce_search_elapsed_ms","gce_search_errors",
             "gce_lookup_calls","gce_lookup_elapsed_ms","gce_lookup_errors", *TRACE_FIELDS)
            if record.get(key) is not None}
        attributes[ATTR+"request_ref"]=ref
        attributes[ATTR+"journal_status"]=journal_status
        retry = record.get("lexical_retry")
        if retry is not None:
            attributes.update({ATTR+"lexical_retry_outcome": retry["outcome"],
                               ATTR+"lexical_retry_first_ms": retry["first_elapsed_ms"],
                               ATTR+"lexical_retry_second_ms": retry["second_elapsed_ms"]})
        attributes=safe_attributes({"attributes":attributes},ref)
        attributes[ATTR+"export.observed_spans"]=3
        attributes[ATTR+"export.omitted_spans"]=0
        attributes[ATTR+"runtime"]=runtime
        pg = record.get("postgres_observations")
        if pg:
            attributes[ATTR+"postgres_retry_count"] = pg["retry_count"]
            attributes[ATTR+"postgres_observations_status"] = pg["status"]
            attributes[ATTR+"postgres_skipped"] = pg["skipped"]
        query_id = os.urandom(8)
        end=self.stamp()
        for name,sid,parent,start,finish,error,attrs in (
            ("repo_search.request",root_id,b"",self.start_ns,end,False,attributes),
            ("repo_search.prepared_query" if prepared else "repo_search.federated_query",query_id,root_id,self.start_ns,query_end,False,{ATTR+"request_ref":ref}),
            ("repo_search.journal",os.urandom(8),root_id,journal_start,journal_end,journal_status!="RECORDED",{ATTR+"request_ref":ref,ATTR+"journal_status":journal_status}),
        ):
            if not self.start_ns<=start<=finish<=end:
                raise ValueError("INVALID_PREVIEW_TRACE_TIME")
            span=scope.spans.add(trace_id=bytes.fromhex(self.trace_id),span_id=sid,parent_span_id=parent,
                                name=name,kind=1,start_time_unix_nano=start,end_time_unix_nano=finish)
            for key,value in sorted(attrs.items()):
                put_attribute(span,key,value)
            if error: span.status.code=2
        if pg:
            # Prioritize actual failures and retries if the bounded export cannot
            # carry every healthy attempt. The private journal retains more rows.
            rows = sorted(pg["attempts"], key=lambda r: (r["outcome"] == "OK" and r["attempt"] == 1,
                                                        r["start_offset_ns"]))
            for row in rows:
                start = self.start_ns + row["start_offset_ns"]
                finish = self.start_ns + row["end_offset_ns"]
                if not self.start_ns <= start <= finish <= query_end:
                    raise ValueError("INVALID_POSTGRES_ATTEMPT_TIME")
                name = "repo_search.postgres_admission" if row["outcome"] == "SKIPPED" else "repo_search.postgres_attempt"
                span = scope.spans.add(trace_id=bytes.fromhex(self.trace_id), span_id=os.urandom(8),
                                       parent_span_id=query_id, name=name, kind=1,
                                       start_time_unix_nano=start, end_time_unix_nano=finish)
                put_attribute(span, ATTR+"request_ref", ref)
                for key in ("shard_id", "source_id", "artifact_identity", "generation_id", "attempt",
                            "stage", "outcome", "error_class", "connection_scope"):
                    value = row[key]
                    if value is None:
                        continue
                    valid = (type(value) is int and 0 <= value <= 2 if key == "attempt"
                             else isinstance(value, str) and bool(re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value)))
                    if not valid:
                        raise ValueError("INVALID_POSTGRES_ATTEMPT_ATTRIBUTE")
                    put_attribute(span, ATTR+key, value)
                if row["outcome"] == "ERROR":
                    span.status.code = 2
                if request.ByteSize() > MAX_BYTES - 256:
                    del scope.spans[-1]
                    break
            total = 3 + pg["started"] + pg["skipped"]
            for attribute in scope.spans[0].attributes:
                if attribute.key == ATTR+"export.observed_spans":
                    attribute.value.int_value = total
                elif attribute.key == ATTR+"export.omitted_spans":
                    attribute.value.int_value = total-len(scope.spans)
        if request.ByteSize()>MAX_BYTES:
            raise ValueError("PREVIEW_TRACE_TOO_LARGE")
        return request.SerializeToString(deterministic=True)

    def export(self,record,query_end,journal_start,journal_end,journal_status,sender):
        try:
            payload=self.payload(record,query_end,journal_start,journal_end,journal_status)
            if sender is None:
                status="NOT_CONFIGURED"
            else:
                status=sender(payload).get("delivery")
                if status not in DELIVERY: status="UNKNOWN"
        except (ValueError,OSError,TypeError,AttributeError):
            status="UNKNOWN"
        logging.getLogger(__name__).info("preview trace=%s ref=%s delivery=%s",self.trace_id,record["request_ref"],status)
        return status


def configured_sender():
    token=os.environ.get("REPO_SEARCH_PREVIEW_OTLP_TOKEN")
    if not token:
        return None
    def send(payload):
        return send_https(KEYRING_HOST,payload,basic_auth(KEYRING_INSTANCE,token))
    return send
