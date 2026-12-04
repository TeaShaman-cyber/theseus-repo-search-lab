"""Historical protected Preview acceptance; explicit execution only."""
import hashlib
import json

from preview_rpc import PreviewRPC

URL = 'https://theseus-repo-search-preview-c60cx78il-semyon-s-nakama.vercel.app/mcp'

def verify(client):
    init = client.initialize('theseus-preview-verifier')
    assert init["serverInfo"]["name"]=="Repo Search prepared-split research canary"
    call = client.call
    tools=client.rpc("tools/list",{})
    assert {t["name"] for t in tools["tools"]}=={"portable_scope","portable_search","portable_context"}
    scope=call("portable_scope",{})
    assert scope["accepted"]==46
    assert set(scope["available"])=={"theseus-digamma","nikolaou-proof-space"}
    cases={"theseus-digamma":("lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero","86de7c71d7b3254749c66ec005e128d51173653e0b5323250358c195e73ddcc6"),"nikolaou-proof-space":("lean:PD.Primes.E'","6fcde428b6621ea3dd36e331055798a0cd122f4c1d486b64451880e78c627ce6")}
    digests={}
    for source,(name,expected) in cases.items():
        s=call("portable_search",{"source":source,"query":name})
        c=call("portable_context",{"source":source,"declaration":name})
        m=call("portable_search",{"source":source,"query":"zzq_no_such_declaration_923"})
        assert s["status"]=="FOUND"
        assert m["status"]=="UNKNOWN"
        digest=hashlib.sha256(json.dumps({"hits":s["hits"],"context":c["context"],"miss":m["hits"]},sort_keys=True).encode()).hexdigest()
        assert digest==expected,(source,digest)
        digests[source]=digest
    print(json.dumps({"status":"PASS","calls":client.count,"scope":scope,"result_sha256":digests},sort_keys=True))


def main():
    verify(PreviewRPC.from_environment(URL))


if __name__ == "__main__":
    main()
