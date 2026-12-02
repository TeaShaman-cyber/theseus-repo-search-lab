"""Fixed-target protected Preview journal; only a password is configured."""
import os
import psycopg
from postgres_journal import PostgresJournal

def configured_journal():
    password = os.environ.get("REPO_SEARCH_JOURNAL_PASSWORD")
    if not password:
        return None

    def connect():
        return psycopg.connect(
            host="ep-red-mountain-bg4gbfcy.c-9.eu-central-1.aws.neon.tech",
            port=5432, dbname="repo_search_feedback_issue162",
            user="repo_search_journal_writer", password=password,
            sslmode="verify-full", sslrootcert="system",
            channel_binding="require", connect_timeout=8,
            options="-c statement_timeout=8000")
    return PostgresJournal(connect)
