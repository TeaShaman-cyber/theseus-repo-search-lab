import collections
import json
import os
import threading
import time
from pathlib import Path
from theseus_repo_search.accepted_catalog import load_accepted_catalog
from theseus_repo_search.turso_materializer import TursoHttpClient
from theseus_repo_search.turso_query import search_turso_catalog

class MeteredClient(TursoHttpClient):
    def __init__(self):
        super().__init__(organization=os.environ["REPO_SEARCH_TURSO_ORGANIZATION"],platform_base_url=os.environ["REPO_SEARCH_TURSO_PLATFORM_URL"])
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
                self.counters["sql_response_reencoded_bytes"]+=len(json.dumps(result,ensure_ascii=False,separators=(",",":")).encode())
                for item in result.get("results",[]):
                    response=item.get("response",{})
                    if response.get("type")!="execute":
                        continue
                    data=response["result"]
                    self.counters["sql_statements"]+=1
                    self.counters["returned_rows"]+=len(data.get("rows",[]))
                    for key in ("rows_read","rows_written","query_duration_ms"):
                        val=data.get(key)
                        if type(val) in (int,float):
                            self.fields[key]+=1
                            self.counters[key]+=val
        return result

if __name__=="__main__":
    import sys
    mode=sys.argv[1]
    client=MeteredClient()
    catalog=load_accepted_catalog(Path("producer/accepted-corpora.json"))
    start=time.monotonic()
    result=search_turso_catalog(catalog,client,query="Monotone LipschitzWith",limit=5,ranking=mode)
    receipt={"ranking":mode,"elapsed_s":round(time.monotonic()-start,3),"searched":result.searched_corpora,
             "unavailable":len(result.unavailable_corpora),"hits":len(result.hits),
             "candidate_limit_per_corpus":result.candidate_limit_per_corpus or 5,
             "counters":dict(client.counters),"server_metric_coverage":dict(client.fields)}
    print(json.dumps(receipt))
    assert result.searched_corpora==46 and not result.unavailable_corpora
