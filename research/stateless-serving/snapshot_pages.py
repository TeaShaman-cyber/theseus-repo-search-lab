"""Opt-in fixed result pages. SQLite is only a disposable qualification store."""
import hashlib
import re
import sqlite3
import time
import uuid
from contextlib import closing

from theseus_repo_search.cli import _error_payload
from theseus_repo_search.errors import RepoSearchError
from theseus_repo_search.json_contract import strict_json_loads
from theseus_repo_search.search_pages import _encode, _validate, _page

TTL = 900
MAX_LIVE = 8
MAX_BYTES = 8 * 1024 * 1024
MAX_PAGE_BYTES = 256 * 1024
CURSOR = re.compile(r"v1\.([a-f0-9]{32})\.([a-f0-9]{64})\.([1-9][0-9]{0,4})")


def error(code, message):
    if code.startswith("UNKNOWN_"):
        return {"status":"UNKNOWN","code":code,"message":message}
    return _error_payload(RepoSearchError(code, message))


def quota_error():
    return RepoSearchError("BLOCKED_SEARCH_SNAPSHOT_QUOTA", "eight live snapshots already exist; wait for expiration")


class SQLiteSnapshotStore:
    """Local cross-process test donor, not a serverless persistence backend."""

    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS snapshots (owner TEXT, id TEXT, expires INTEGER NOT NULL, body BLOB NOT NULL, PRIMARY KEY(owner,id))")

    def count(self, owner, now):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT count(*) FROM snapshots WHERE owner=? AND expires>?", (owner, now)).fetchone()[0]

    def put(self, owner, snapshot_id, expires, body, now):
        # The atomic admission check is required even if a preliminary check
        # preceded a slow search. No replacement or TTL extension.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM snapshots WHERE expires<=?", (now,))
            if db.execute("SELECT count(*) FROM snapshots WHERE owner=?", (owner,)).fetchone()[0] >= MAX_LIVE:
                raise quota_error()
            db.execute("INSERT INTO snapshots VALUES (?,?,?,?)", (owner, snapshot_id, expires, body))

    def get(self, owner, snapshot_id, now):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT body FROM snapshots WHERE owner=? AND id=? AND expires>?",
                             (owner, snapshot_id, now)).fetchone()
            return None if row is None else row[0]


class Pages:
    """One trusted owner scope, injected by a host; never inferred from tool input."""

    def __init__(self, store, owner, *, clock=time.time):
        self.store, self.owner, self.clock = store, owner, clock

    def admission(self, page_size, route):
        if type(page_size) is not int or not 1 <= page_size <= 10 or route not in ("raw","formal"):
            raise RepoSearchError("BLOCKED_QUERY_BOUNDS", "page size 1..10 and route raw/formal required")
        if self.store.count(self.owner, int(self.clock())) >= MAX_LIVE:
            raise quota_error()

    def _render(self, body, snapshot_id, digest, offset):
        result = _page(body["payload"], body["page_size"], digest, offset)
        meta = result["pagination"]
        meta.update(route=body["route"], expires_at_epoch=body["expires"])
        if meta["next_cursor"] is not None:
            meta["next_cursor"] = f"v1.{snapshot_id}.{digest}.{offset+meta['returned']}"
        if len(_encode(result)) > MAX_PAGE_BYTES:
            raise RepoSearchError("BLOCKED_SEARCH_SNAPSHOT", "page exceeds byte budget; reduce page size")
        return result

    def start(self, payload, page_size, route):
        try:
            self.admission(page_size,route)
            _validate(payload,page_size)
            now=int(self.clock())
            snapshot_id=uuid.uuid4().hex
            body={"schema":"theseus.repo-search.server-snapshot.v1","page_size":page_size,
                  "route":route,"expires":now+TTL,"payload":payload}
            raw=_encode(body)
            if len(raw)>MAX_BYTES:
                raise RepoSearchError("BLOCKED_SEARCH_SNAPSHOT","snapshot exceeds 8 MiB; narrow source or candidate budget")
            digest=hashlib.sha256(raw).hexdigest()
            first=self._render(body,snapshot_id,digest,0)
            # Do not publish a cursor whose later page cannot be delivered.
            for offset in range(page_size,len(payload["hits"]),page_size):
                self._render(body,snapshot_id,digest,offset)
            if first["pagination"]["next_cursor"] is not None:
                self.store.put(self.owner,snapshot_id,body["expires"],raw,now)
            return first
        except RepoSearchError as exc:
            return _error_payload(exc)
        except (sqlite3.Error,OSError):
            return error("UNAVAILABLE_SEARCH_SNAPSHOT","snapshot store unavailable")
        except (TypeError,ValueError,UnicodeError,RecursionError):
            return error("BLOCKED_SEARCH_SNAPSHOT","invalid snapshot payload")

    def read(self,cursor):
        try:
            match=CURSOR.fullmatch(cursor)
            if match is None:
                return error("BLOCKED_SEARCH_CURSOR","invalid cursor")
            snapshot_id,digest,position=match.groups()
            now=int(self.clock())
            raw=self.store.get(self.owner,snapshot_id,now)
            if raw is None:
                return error("UNKNOWN_SEARCH_SNAPSHOT","snapshot expired or unavailable in this owner scope")
            if len(raw)>MAX_BYTES or hashlib.sha256(raw).hexdigest()!=digest:
                return error("BLOCKED_SEARCH_SNAPSHOT","snapshot integrity mismatch")
            body=strict_json_loads(raw.decode())
            if body["schema"]!="theseus.repo-search.server-snapshot.v1" or body["route"] not in ("raw","formal"):
                return error("BLOCKED_SEARCH_SNAPSHOT","invalid snapshot format")
            if type(body["expires"]) is not int or body["expires"]<=now:
                return error("UNKNOWN_SEARCH_SNAPSHOT","snapshot expired")
            _validate(body["payload"],body["page_size"])
            offset=int(position)
            if not 1<=body["page_size"]<=10 or offset%body["page_size"] or offset>=len(body["payload"]["hits"]):
                return error("BLOCKED_SEARCH_CURSOR","cursor position outside snapshot")
            return self._render(body,snapshot_id,digest,offset)
        except RepoSearchError as exc:
            return _error_payload(exc)
        except (sqlite3.Error,OSError):
            return error("UNAVAILABLE_SEARCH_SNAPSHOT","snapshot store unavailable")
        except (KeyError,TypeError,ValueError,UnicodeError,RecursionError):
            return error("BLOCKED_SEARCH_SNAPSHOT","invalid snapshot payload")
