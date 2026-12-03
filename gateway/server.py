"""Private, local stdio MCP research adapter. No network listener."""
import argparse
import re
import os
import sqlite3
import stat
import subprocess
from pathlib import Path
from typing import Any, Literal
from pydantic import StrictInt
from typing_extensions import TypedDict

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from mcp.server.mcpserver.exceptions import ToolError
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor

from adapter import Gateway, Journal


def guarded(call, *args, **kwargs):
    try:
        return call(*args, **kwargs)
    except (ValueError, sqlite3.Error, OSError) as exc:
        raise ToolError("INVALID_ARGUMENT_OR_JOURNAL_UNAVAILABLE") from exc

Mode = Literal["discovery", "evidence"]
Failure = Literal["OFF_TARGET", "NO_HIT", "QUERY_FAILED", "PARTIAL", "WRONG_ROUTE", "OTHER"]
Outcome = Literal["IMPROVED", "REGRESSED", "SAME", "MIXED", "UNKNOWN"]
READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True,
                        open_world_hint=False)


class QueryReply(TypedDict):
    request_ref: str
    trace_status: str
    result: dict[str, Any]


class ReadReply(TypedDict):
    status: str
    record: dict[str, Any] | None


class ReviewReply(TypedDict):
    problem_requests: list[dict[str, Any]]
    feedback: list[dict[str, Any]]
    limit_per_collection: int


class FeedbackReply(TypedDict):
    status: str
    feedback_ref: str


def create_server(gateway):
    mcp = MCPServer("Theseus Repository Search")

    @mcp.tool(annotations=READ, structured_output=True)
    def repo_startup() -> QueryReply:
        """Offline architecture and catalog; not a health probe."""
        return guarded(gateway.query, "startup")

    @mcp.tool(annotations=READ, structured_output=True)
    def repo_corpora() -> QueryReply:
        """Accepted corpus identities, not live availability."""
        return guarded(gateway.query, "corpora")

    @mcp.tool(annotations=READ, structured_output=True)
    def repo_search(query: str, source: str | None = None, mode: Mode = "discovery",
                    limit: StrictInt = 5) -> QueryReply:
        """Text retrieval only. Inspect status and coverage; FOUND is not relevance."""
        return guarded(gateway.query, "search", query, source, mode=mode, limit=limit)

    @mcp.tool(annotations=READ, structured_output=True)
    def repo_discover(query: str, source: str | None = None, mode: Mode = "discovery") -> QueryReply:
        """Preferred structural discovery, typed graph neighborhoods and bounded contexts."""
        return guarded(gateway.query, "discover", query, source, mode=mode)

    @mcp.tool(annotations=READ, structured_output=True)
    def repo_context(source: str, declaration: str, depth: StrictInt = 1) -> QueryReply:
        """Exact declaration and bounded source/graph context."""
        return guarded(gateway.query, "context", declaration, source, depth=depth)

    @mcp.tool(annotations=READ, structured_output=True)
    def repo_review(limit: StrictInt = 20) -> ReviewReply:
        """Latest misses/partial/errors and explicit assessments, without private notes."""
        return guarded(gateway.journal.review, limit)

    @mcp.tool(annotations=READ, structured_output=True)
    def repo_request_get(request_ref: str) -> ReadReply:
        """Read a private operational summary by exact request reference."""
        row = guarded(gateway.journal.get, "requests", request_ref)
        return {"status": "FOUND" if row else "UNKNOWN", "record": row}

    @mcp.tool(annotations=WRITE, structured_output=True)
    def repo_feedback(baseline_request_ref: str, failure_class: Failure, outcome: Outcome,
                      result_request_ref: str | None = None, notes: str | None = None) -> FeedbackReply:
        """Append a retrieval assessment to the Repo Search operational journal.

        Stores the baseline request reference, failure class, outcome, optional
        follow-up request reference and optional notes (1..4000 characters).
        Identical assessments reuse their existing record. Returns a feedback
        reference and write status. Existing records, search ranking and corpus
        data are unchanged.
        """
        with gateway.span("repo_search.feedback", {
                "repo_search.baseline_request_ref": baseline_request_ref
                if re.fullmatch(r"[0-9a-f]{32}", baseline_request_ref) else "INVALID",
                "repo_search.failure_class": failure_class,
                "repo_search.outcome": outcome}) as span:
            result = guarded(gateway.journal.feedback, baseline_request_ref, result_request_ref,
                             failure_class, outcome, notes)
            if span is not None:
                span.set_attribute("repo_search.feedback_ref", result["feedback_ref"])
                if result_request_ref is not None:
                    span.set_attribute("repo_search.result_request_ref", result_request_ref)
            return result

    @mcp.tool(annotations=READ, structured_output=True)
    def repo_feedback_get(feedback_ref: str) -> ReadReply:
        """Read exact private feedback record, including explicitly provided notes."""
        row = guarded(gateway.journal.get, "feedback", feedback_ref)
        return {"status": "FOUND" if row else "UNKNOWN", "record": row}

    return mcp


def serve(cli: Path, journal_path: Path, revision: str):
    """Trusted local Python entry point, also used by disposable test harnesses."""
    if not cli.is_absolute() or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("absolute trusted CLI path and exact source revision required")
    journal = Journal(journal_path)
    # Local private trace sink, same owner directory as journal. No HTTP or remote export.
    span_file = journal.path.parent / "spans.jsonl"
    fd = os.open(span_file, os.O_APPEND | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("private regular trace file required")
        provider = TracerProvider(resource=Resource.create({"service.name": "theseus-repo-search-mcp-local"}))
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter(
            out=stream, formatter=lambda span: span.to_json(indent=None) + "\n")))
        try:
            create_server(Gateway(journal, cli, revision,
                                  provider.get_tracer("theseus.repo-search.gateway"))).run(transport="stdio")
        finally:
            provider.shutdown()


def main():
    # The MCP host cannot supply arbitrary paths or launcher arguments.
    argparse.ArgumentParser(description=__doc__).parse_args()
    home = Path.home()
    state = home / ".local/state/theseus-repo-search-mcp"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    revision = subprocess.check_output(
        ["git", "-C", str(home / "work/repo-search-cli"), "rev-parse", "HEAD"],
        text=True, timeout=10).strip()
    serve(home / ".local/bin/repo-search", state / "events.sqlite", revision)


if __name__ == "__main__":
    main()
