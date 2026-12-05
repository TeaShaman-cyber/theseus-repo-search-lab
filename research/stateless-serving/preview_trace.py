"""Bounded observed spans for in-process prepared queries, not CLI traces."""
import logging
import os
import time
import uuid

from compact_trace import ATTR, MAX_BYTES, put_attribute, safe_attributes
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from otlp_export import KEYRING_HOST, KEYRING_INSTANCE, basic_auth, send_https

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
            ("operation","status","cli_revision","catalog_sha256","artifact_identity","elapsed_ms","hits")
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
        end=self.stamp()
        for name,sid,parent,start,finish,error,attrs in (
            ("repo_search.request",root_id,b"",self.start_ns,end,False,attributes),
            ("repo_search.prepared_query" if prepared else "repo_search.federated_query",os.urandom(8),root_id,self.start_ns,query_end,False,{ATTR+"request_ref":ref}),
            ("repo_search.journal",os.urandom(8),root_id,journal_start,journal_end,journal_status!="RECORDED",{ATTR+"request_ref":ref,ATTR+"journal_status":journal_status}),
        ):
            if not self.start_ns<=start<=finish<=end:
                raise ValueError("INVALID_PREVIEW_TRACE_TIME")
            span=scope.spans.add(trace_id=bytes.fromhex(self.trace_id),span_id=sid,parent_span_id=parent,
                                name=name,kind=1,start_time_unix_nano=start,end_time_unix_nano=finish)
            for key,value in sorted(attrs.items()):
                put_attribute(span,key,value)
            if error: span.status.code=2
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
