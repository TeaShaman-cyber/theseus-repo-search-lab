"""Private, opt-in OAuth front door adapted from the VZ canary.

The login origin MUST be independently protected by Vercel Authentication.
This app does not itself authenticate the browser owner. Do not expose an
alias until the platform routing/protection invariants have been qualified.
"""
import re
from urllib.parse import parse_qs, urlencode

from oauth_support import (
    OAuthConfig,
    exchange_authorization_code,
    exchange_refresh_token,
    issue_authorization_code,
    oauth_authorization_server_metadata,
    oauth_protected_resource_metadata,
    validate_authorization_request,
    verify_access_token,
    www_authenticate_challenge,
)
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse

HOST = re.compile(r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.vercel\.app")
REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
CLIENT_ID = "chatgpt-repo-search"
MAX_BODY = 16384


def configured_oauth(env):
    mode = env.get("REPO_SEARCH_CLIENT_AUTH", "protected")
    if mode == "protected":
        return None
    if mode != "oauth" or env.get("VERCEL_ENV") != "preview":
        raise ValueError("unknown client authentication mode")
    issuer = env.get("REPO_SEARCH_OAUTH_ISSUER", "")
    login = env.get("REPO_SEARCH_OAUTH_LOGIN_ORIGIN", "")
    secret = env.get("REPO_SEARCH_OAUTH_SIGNING_SECRET", "")
    if (not HOST.fullmatch(issuer) or not HOST.fullmatch(login)
            or issuer == login or len(secret) < 32):
        raise ValueError("OAuth configuration incomplete")
    return OAuthConfig(issuer=issuer, resource=issuer+"/mcp",
                       authorization_origin=login, client_id=CLIENT_ID,
                       signing_secret=secret, redirect_uris=(REDIRECT,))


def _response(error, status, headers=None):
    return JSONResponse({"error": error}, status_code=status,
                        headers={"Cache-Control": "no-store", **(headers or {})})


def _single_values(pairs):
    values = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("duplicate parameter")
        values[key] = value
    return values


async def _form(request):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/x-www-form-urlencoded":
        raise ValueError("invalid content type")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BODY:
            raise ValueError("request too large")
    pairs = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=16)
    return _single_values((key, value) for key, group in pairs.items() for value in group)


def _origin(request):
    hosts = request.headers.getlist("host")
    if len(hosts) != 1 or request.url.scheme != "https":
        return ""
    return "https://" + hosts[0]


def client_gate(backend, env):
    config = configured_oauth(env)
    if config is None:
        return backend

    async def app(scope, receive, send):
        if scope["type"] != "http":
            await backend(scope, receive, send)
            return
        req = Request(scope, receive)
        origin, path, method = _origin(req), scope["path"], req.method
        response = None
        if origin == config.authorization_origin and path == "/oauth/authorize" and method == "GET":
            # The platform login alias is the human gate. The application never
            # issues codes from the public machine origin.
            try:
                if len(scope.get("query_string", b"")) > MAX_BODY:
                    raise ValueError("query too large")
                params = _single_values(req.query_params.multi_items())
                normalized = validate_authorization_request(params, config)
                code = issue_authorization_code(normalized, config, subject="vercel-authenticated-owner")
                query = urlencode({"code":code,"state":normalized["state"],"iss":config.issuer})
                response = RedirectResponse(normalized["redirect_uri"]+"?"+query, status_code=302,
                                            headers={"Cache-Control":"no-store", "Referrer-Policy":"no-referrer"})
            except ValueError:
                response = _response("invalid_request", 400)
        elif origin == config.issuer:
            if path in ("/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/mcp") and method == "GET":
                response = JSONResponse(oauth_protected_resource_metadata(config))
            elif path == "/.well-known/oauth-authorization-server" and method == "GET":
                response = JSONResponse(oauth_authorization_server_metadata(config))
            elif path == "/oauth/token" and method == "POST":
                try:
                    form = await _form(req)
                    grant = form.get("grant_type")
                    if grant == "authorization_code":
                        payload = exchange_authorization_code(form, config)
                    elif grant == "refresh_token":
                        payload = exchange_refresh_token(form, config)
                    else:
                        raise ValueError("unsupported grant")
                    response = JSONResponse(payload, headers={"Cache-Control":"no-store","Pragma":"no-cache"})
                except (ValueError, UnicodeError):
                    response = _response("invalid_grant", 400)
            elif path == "/mcp":
                headers = req.headers.getlist("authorization")
                try:
                    if len(headers) != 1 or not headers[0].startswith("Bearer ") or len(headers[0]) > MAX_BODY:
                        raise ValueError("missing bearer")
                    claims = verify_access_token(headers[0][7:], config)
                    if claims.get("sub") != "vercel-authenticated-owner":
                        raise ValueError("subject mismatch")
                except ValueError:
                    response = _response("unauthorized", 401,
                        {"WWW-Authenticate":www_authenticate_challenge(config)})
                else:
                    await backend(scope, receive, send)
                    return
        if response is None:
            response = _response("not_found", 404)
        await response(scope, receive, send)

    return app
