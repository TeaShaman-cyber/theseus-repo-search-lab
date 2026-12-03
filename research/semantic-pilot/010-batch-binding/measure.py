import collections
import hashlib
import json
import os
import threading
import time
from dataclasses import asdict
from pathlib import Path
from theseus_repo_search.accepted_catalog import load_accepted_catalog, accepted_catalog_sha256
from theseus_repo_search.turso_materializer import TursoHttpClient
from theseus_repo_search.turso_query import search_turso_catalog

class MeteredClient(TursoHttpClient):
    def __init__(self):
        super().__init__(organization=os.environ["REPO_SEARCH_TURSO_ORGANIZATION"],
                         platform_base_url=os.environ["REPO_SEARCH_TURSO_PLATFORM_URL"])
        self.lock=threading.Lock()
        self.counters=collections.Counter()
        self.fields=collections.Counter()
    def _json_request(self,method,url,**kwargs):
        is_sql=url.endswith("/v2/pipeline")
        result=super()._json_request(method,url,**kwargs)
        with self.lock:
            self.counters["http_requests"]+=1
            if is_sql and isinstance(result,dict):
                self.counters["sql_http_requests"]+=1
                for item in result.get("results",[]):
                    response=item.get("response",{})
                    if response.get("type")!="execute":
                        continue
                    data=response["result"]
                    self.counters["sql_statements"]+=1
                    self.counters["returned_rows"]+=len(data.get("rows",[]))
                    for key in ("rows_read","rows_written"):
                        val=data.get(key)
                        if type(val) is int:
                            self.fields[key]+=1
                            self.counters[key]+=val
        return result

catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
assert accepted_catalog_sha256(catalog)=="fdf796c6bb7c8870f82d45a576ff19de6cba267c4981d6e0c4d3d27b2dcc5349"
for source,query in (("mathlib-order","map bound"),("openai-long-gaps","sum product"),
                     ("poincare-proof-endpoints","Monotone LipschitzWith")):
    client=MeteredClient()
    start=time.monotonic()
    result=search_turso_catalog(catalog,client,query=query,source_id=source,limit=20)
    digest=hashlib.sha256(json.dumps(asdict(result),sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
    assert result.searched_corpora==1 and not result.unavailable_corpora
    assert client.fields["rows_read"]==client.fields["rows_written"]==client.counters["sql_statements"]
    assert client.counters["rows_written"]==0
    print(json.dumps({"source":source,"query":query,"elapsed_s":round(time.monotonic()-start,3),
                      "hits":len(result.hits),"result_sha256":digest,"counters":dict(client.counters),
                      "server_metric_coverage":dict(client.fields)}),flush=True)
