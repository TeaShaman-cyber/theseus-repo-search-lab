"""Local synthetic contract for the VZ-derived private OAuth front door."""
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2 as httpx
from starlette.responses import JSONResponse

from client_oauth import client_gate, configured_oauth
from oauth_support import _pkce_challenge

PUBLIC = "https://repo-search-client-fixture.vercel.app"
LOGIN = "https://repo-search-login-fixture.vercel.app"
ENV = {
    "REPO_SEARCH_CLIENT_AUTH": "oauth",
    "VERCEL_ENV": "preview",
    "REPO_SEARCH_OAUTH_ISSUER": PUBLIC,
    "REPO_SEARCH_OAUTH_LOGIN_ORIGIN": LOGIN,
    "REPO_SEARCH_OAUTH_SIGNING_SECRET": "synthetic-only-" + "x"*48,
}
REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
VERIFIER = "v"*48

class ClientOAuthTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls = 0
        async def backend(scope, receive, send):
            self.calls += 1
            await JSONResponse({"backend": True})(scope, receive, send)
        self.app = client_gate(backend, ENV)
        self.config = configured_oauth(ENV)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), follow_redirects=False)
        self.addAsyncCleanup(self.client.aclose)

    def params(self):
        return {"response_type":"code","client_id":self.config.client_id,
                "redirect_uri":REDIRECT,"resource":PUBLIC+"/mcp",
                "code_challenge":_pkce_challenge(VERIFIER),"code_challenge_method":"S256",
                "state":"fixture-state","scope":"repo-search:read offline_access"}

    async def code(self):
        response = await self.client.get(LOGIN+"/oauth/authorize",params=self.params())
        self.assertEqual(response.status_code,302)
        location = urlsplit(response.headers["location"])
        self.assertEqual(location.scheme+"://"+location.netloc+location.path,REDIRECT)
        return parse_qs(location.query)["code"][0]

    async def exchange(self, code, **changes):
        form={"grant_type":"authorization_code","client_id":self.config.client_id,
              "resource":PUBLIC+"/mcp","redirect_uri":REDIRECT,
              "code":code,"code_verifier":VERIFIER}
        form.update(changes)
        return await self.client.post(PUBLIC+"/oauth/token",data=form)

    async def test_complete_local_oauth_and_backend_access(self):
        response = await self.exchange(await self.code())
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers["cache-control"],"no-store")
        tokens=response.json()
        self.assertEqual((await self.client.post(PUBLIC+"/mcp",headers={"Authorization":"Bearer "+tokens["access_token"]})).status_code,200)
        self.assertEqual(self.calls,1)
        refresh=await self.client.post(PUBLIC+"/oauth/token",data={"grant_type":"refresh_token",
            "client_id":self.config.client_id,"resource":PUBLIC+"/mcp","refresh_token":tokens["refresh_token"]})
        self.assertEqual(refresh.status_code,200)

    async def test_metadata_and_anonymous_mcp_denial(self):
        meta=await self.client.get(PUBLIC+"/.well-known/oauth-protected-resource/mcp")
        self.assertEqual(meta.json()["resource"],PUBLIC+"/mcp")
        auth=await self.client.get(PUBLIC+"/.well-known/oauth-authorization-server")
        self.assertEqual(auth.json()["authorization_endpoint"],LOGIN+"/oauth/authorize")
        denied=await self.client.post(PUBLIC+"/mcp")
        self.assertEqual(denied.status_code,401)
        self.assertIn(PUBLIC+"/.well-known/oauth-protected-resource/mcp",denied.headers["www-authenticate"])
        self.assertEqual(self.calls,0)

    async def test_public_and_unknown_origins_cannot_authorize(self):
        for origin in (PUBLIC,"https://other.invalid"):
            self.assertEqual((await self.client.get(origin+"/oauth/authorize",params=self.params())).status_code,404)
        self.assertEqual(self.calls,0)

    async def test_invalid_client_redirect_resource_and_pkce(self):
        for key,value in (("client_id","wrong"),("redirect_uri","https://other.invalid/cb"),
                          ("resource","https://other.invalid/mcp"),("code_challenge_method","plain")):
            params={**self.params(),key:value}
            self.assertEqual((await self.client.get(LOGIN+"/oauth/authorize",params=params)).status_code,400)
        code=await self.code()
        self.assertEqual((await self.exchange(code,code_verifier="w"*48)).status_code,400)
        self.assertEqual(self.calls,0)

    async def test_no_other_public_paths_or_login_mcp(self):
        for url in (PUBLIC+"/healthz", PUBLIC+"/other", LOGIN+"/mcp", LOGIN+"/oauth/token"):
            self.assertEqual((await self.client.get(url)).status_code,404)
        self.assertEqual(self.calls,0)

    async def test_invalid_bearer_and_wrong_token_type(self):
        code=await self.code()
        tokens=(await self.exchange(code)).json()
        for value in ("invalid",tokens["refresh_token"],code):
            self.assertEqual((await self.client.post(PUBLIC+"/mcp",headers={"Authorization":"Bearer "+value})).status_code,401)
        self.assertEqual(self.calls,0)

    def test_partial_config_fails_closed(self):
        with self.assertRaises(ValueError):
            configured_oauth({"REPO_SEARCH_CLIENT_AUTH":"oauth"})
        with self.assertRaises(ValueError):
            configured_oauth({**ENV,"REPO_SEARCH_OAUTH_LOGIN_ORIGIN":PUBLIC})
        with self.assertRaises(ValueError):
            configured_oauth({**ENV,"VERCEL_ENV":"production"})
        self.assertIsNone(configured_oauth({}))

    async def test_real_mcp_transport_with_bearer(self):
        from canary import create_app, preview_security

        backend = create_app(None,transport_security=preview_security(PUBLIC.removeprefix("https://")))
        async with backend.router.lifespan_context(backend):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client_gate(backend,ENV)),
                    base_url=PUBLIC,headers={"Accept":"application/json, text/event-stream"}) as client:
                request={"jsonrpc":"2.0","id":1,"method":"initialize","params":{
                    "protocolVersion":"2025-11-25","capabilities":{},
                    "clientInfo":{"name":"oauth-fixture","version":"1"}}}
                self.assertEqual((await client.post("/mcp",json=request)).status_code,401)
                tokens=(await self.exchange(await self.code())).json()
                client.headers["Authorization"]="Bearer "+tokens["access_token"]
                init=await client.post("/mcp",json=request)
                self.assertEqual(init.status_code,200)
                self.assertEqual(init.json()["result"]["serverInfo"]["name"],
                                 "Repo Search prepared-split research canary")
                tools=await client.post("/mcp",json={"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}})
                self.assertEqual(tools.status_code,200)
                self.assertEqual({t["name"] for t in tools.json()["result"]["tools"]},
                                 {"portable_scope","portable_search","portable_context"})

    async def test_duplicate_parameters_and_authorization_fail_closed(self):
        url=LOGIN+"/oauth/authorize?"+urlencode(self.params())+"&client_id=duplicate"
        self.assertEqual((await self.client.get(url)).status_code,400)
        tokens=(await self.exchange(await self.code())).json()
        bearer="Bearer "+tokens["access_token"]
        r=await self.client.post(PUBLIC+"/mcp",headers=[("Authorization",bearer),("Authorization",bearer)])
        self.assertEqual(r.status_code,401)
        self.assertEqual(self.calls,0)
