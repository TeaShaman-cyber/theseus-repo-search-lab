"""Cross-instance fixed roster pagination, including explicit expiry."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from snapshot_pages import Pages, SQLiteSnapshotStore
from federation_tools import Federation
import test_federation
from test_federation import CATALOG


def roster(query="alpha", grouped=False):
    hits=[{"candidate_id":f"id-{i}","text":f"statement {i}","source_id":"fixture"} for i in range(7)]
    payload={"status":"DEGRADED","query":query,"catalog_sha256":"a"*64,
             "hits":hits,"unavailable":[{"source_id":"missing"}],"unavailable_corpora":1,
             "searched_corpora":1}
    if grouped:
        payload["groups"]=[{"representative_candidate_id":h["candidate_id"],
                           "occurrence_count":2,"occurrences":[{"overrides":{}},{"overrides":{"source_id":"other"}}]} for h in hits]
        payload["grouping"]={"returned_group_count":7,"returned_occurrence_count":14}
    return payload


class SnapshotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"pages.sqlite"
        self.now=1000
        self.clock=lambda:self.now

    def pages(self, owner="owner"):
        return Pages(SQLiteSnapshotStore(self.path),owner,clock=self.clock)

    async def call(self, service, tool, args):
        # Exercise the actual JSON-RPC transport on a new app each time.
        return await test_federation.FederationTests.call(self,service,tool,args)

    async def test_full_roster_across_independent_apps(self):
        payload=roster(grouped=True)
        service=Federation(CATALOG,Mock(),pages=self.pages())
        with patch.object(service,"capture",return_value=payload) as capture:
            page=await self.call(service,"repo_search_start",{"query":"alpha","route":"raw",
                                  "candidate_budget":20,"page_size":3,"grouped":True})
        capture.assert_called_once_with("alpha",None,20,3,"discovery",True,"coverage")
        pages=[page]
        while pages[-1]["pagination"]["next_cursor"]:
            fresh=Federation(CATALOG,Mock(side_effect=AssertionError("unexpected reader")),pages=self.pages())
            cursor=pages[-1]["pagination"]["next_cursor"]
            next_page=await self.call(fresh,"repo_search_page",{"cursor":cursor})
            self.assertEqual(next_page,await self.call(fresh,"repo_search_page",{"cursor":cursor}))
            pages.append(next_page)
        self.assertEqual([h for p in pages for h in p["hits"]],payload["hits"])
        self.assertEqual([g for p in pages for g in p["groups"]],payload["groups"])
        self.assertEqual(sum(p["grouping"]["returned_occurrence_count"] for p in pages),14)
        self.assertTrue(pages[-1]["pagination"]["exhausted"])
        for p in pages:
            self.assertEqual(p["status"],"DEGRADED")
            self.assertEqual(p["unavailable"],payload["unavailable"])
            self.assertEqual(p["pagination"]["route"],"raw")

    def test_expiry_owner_isolation_and_route_separation(self):
        pages=self.pages()
        a=pages.start(roster("original"),2,"raw")
        b=pages.start(roster("Monotone"),2,"formal")
        ca=a["pagination"]["next_cursor"]
        cb=b["pagination"]["next_cursor"]
        self.assertNotEqual(ca,cb)
        self.assertEqual(pages.read(ca)["query"],"original")
        self.assertEqual(pages.read(cb)["pagination"]["route"],"formal")
        self.assertEqual(self.pages("other").read(ca)["code"],"UNKNOWN_SEARCH_SNAPSHOT")
        self.now+=899
        self.assertEqual(pages.read(ca)["pagination"]["offset"],2)
        self.now+=1
        self.assertEqual(pages.read(ca)["code"],"UNKNOWN_SEARCH_SNAPSHOT")
        self.assertEqual(pages.read(cb)["code"],"UNKNOWN_SEARCH_SNAPSHOT")

    def test_bounds_and_quota_before_search(self):
        service=Federation(CATALOG,Mock(),pages=self.pages())
        with patch.object(service,"capture") as capture:
            result=service.search_start("alpha",None,51,3,"discovery",False,"coverage","raw")
            self.assertEqual(result["code"],"BLOCKED_QUERY_BOUNDS")
            capture.assert_not_called()
        for i in range(8):
            self.assertIn("pagination",self.pages().start(roster(str(i)),2,"raw"))
        with patch.object(service,"capture") as capture:
            result=service.search_start("alpha",None,20,3,"discovery",False,"coverage","raw")
            self.assertEqual(result["code"],"BLOCKED_SEARCH_SNAPSHOT_QUOTA")
            capture.assert_not_called()
        self.now+=900
        self.assertIn("pagination",self.pages().start(roster(),2,"raw"))

    def test_bad_cursor_and_corrupt_snapshot(self):
        pages=self.pages()
        cursor=pages.start(roster(),2,"raw")["pagination"]["next_cursor"]
        self.assertEqual(pages.read("bad")["code"],"BLOCKED_SEARCH_CURSOR")
        self.assertEqual(pages.read(cursor.rsplit(".",1)[0]+".999")["code"],"BLOCKED_SEARCH_CURSOR")
        import sqlite3
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE snapshots SET body=?", (b"{}",))
        self.assertEqual(pages.read(cursor)["code"],"BLOCKED_SEARCH_SNAPSHOT")

    async def test_tools_not_registered_without_store(self):
        import httpx2 as httpx
        from canary import create_app
        app=create_app(None,federation=Federation(CATALOG,Mock()))
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:8000",headers={"Accept":"application/json, text/event-stream"}) as client:
                response=await client.post("/mcp",json={"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}})
        tools={t["name"] for t in response.json()["result"]["tools"]}
        self.assertIn("repo_search",tools)
        self.assertNotIn("repo_search_start",tools)
        self.assertNotIn("repo_search_page",tools)

    def test_expired_cursor_is_unknown_not_search_error(self):
        cursor=self.pages().start(roster(),2,"raw")["pagination"]["next_cursor"]
        self.now+=900
        self.assertEqual(self.pages().read(cursor)["status"],"UNKNOWN")

    def test_page_and_snapshot_bounds_precede_storage(self):
        pages=self.pages()
        for bound in ("MAX_BYTES","MAX_PAGE_BYTES"):
            with self.subTest(bound=bound), patch("snapshot_pages."+bound,100):
                self.assertEqual(pages.start(roster(),2,"raw")["code"],"BLOCKED_SEARCH_SNAPSHOT")
                self.assertEqual(pages.store.count("owner",self.now),0)
        first=pages.start(roster(),7,"raw")
        self.assertTrue(first["pagination"]["exhausted"])
        self.assertEqual(pages.store.count("owner",self.now),0)

    def test_store_quota_is_atomic_after_preflight(self):
        from theseus_repo_search.errors import RepoSearchError
        store=self.pages().store
        for i in range(8):
            store.put("owner",str(i),self.now+900,b"fixture",self.now)
        with self.assertRaises(RepoSearchError) as raised:
            store.put("owner","new",self.now+900,b"fixture",self.now)
        self.assertEqual(raised.exception.code,"BLOCKED_SEARCH_SNAPSHOT_QUOTA")
        self.assertEqual(store.count("owner",self.now),8)

    def test_store_failure_does_not_repeat_search_or_return_cursor(self):
        import sqlite3
        pages=self.pages()
        with patch.object(pages.store,"put",side_effect=sqlite3.OperationalError("unavailable")):
            result=pages.start(roster(),2,"raw")
        self.assertEqual(result["status"],"UNAVAILABLE")
        self.assertNotIn("pagination",result)
