"""Research adapter for a dedicated append-only operational journal.

Connections are provided by trusted server configuration, never MCP input.
No migration, credential acquisition, or fallback to SQLite at request time.
"""
from contextlib import contextmanager

import psycopg
from adapter import FeedbackJournal, REF, encode, require


class PostgresJournal(FeedbackJournal):
    def __init__(self, connect):
        self._connect = connect

    @contextmanager
    def _transaction(self):
        try:
            with self._connect() as conn:
                row = conn.execute("SELECT current_database(), current_user").fetchone()
                require(row == ("repo_search_feedback_issue162", "repo_search_journal_writer"),
                        "JOURNAL_DATABASE_MISMATCH")
                yield conn
        except psycopg.Error:
            raise ValueError("JOURNAL_STORAGE_UNAVAILABLE") from None

    @staticmethod
    def _validate(table, ref):
        require(table in ("requests", "feedback"), "INVALID_TABLE")
        require(isinstance(ref, str) and REF.fullmatch(ref), "INVALID_REF")

    def get(self, table, ref):
        self._validate(table, ref)
        with self._transaction() as conn:
            row = conn.execute(f"SELECT record FROM repo_search_journal.{table} WHERE ref=%s", (ref,)).fetchone()
        return row[0] if row else None

    def put(self, table, ref, record):
        self._validate(table, ref)
        with self._transaction() as conn:
            inserted = conn.execute(
                f"INSERT INTO repo_search_journal.{table}(ref,record) VALUES (%s,%s::jsonb) "
                "ON CONFLICT(ref) DO NOTHING", (ref, encode(record))).rowcount
            row = conn.execute(f"SELECT record FROM repo_search_journal.{table} WHERE ref=%s", (ref,)).fetchone()
            observed = row[0] if row else None
            expected = {k:v for k,v in record.items() if k != "received_at"}
            require(isinstance(observed, dict) and
                    {k:v for k,v in observed.items() if k != "received_at"} == expected,
                    "JOURNAL_READBACK_MISMATCH")
        return "RECORDED" if inserted else "UNCHANGED"

    def review(self, limit):
        require(type(limit) is int and 1 <= limit <= 100, "INVALID_REVIEW_LIMIT")
        with self._transaction() as conn:
            requests = conn.execute(
                "SELECT record FROM repo_search_journal.requests WHERE record->>'status' IN "
                "('UNKNOWN','DEGRADED','BLOCKED','UNAVAILABLE','ERROR','BLOCKED_IDENTITY') "
                "ORDER BY record->>'received_at' DESC, ref LIMIT %s", (limit,)).fetchall()
            feedback = conn.execute(
                "SELECT record - 'notes' FROM repo_search_journal.feedback "
                "ORDER BY record->>'received_at' DESC, ref LIMIT %s", (limit,)).fetchall()
        return {"problem_requests": [row[0] for row in requests],
                "feedback": [row[0] for row in feedback], "limit_per_collection": limit}
