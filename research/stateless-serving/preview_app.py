"""Research ASGI entrypoint; deployment protection is mandatory.
Each HTTP invocation owns its MCP lifespan, including on hosts without
ASGI startup events. No long-lived sessions or external backend credentials.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "canary"))
from canary import Bundle, create_app, preview_security
from client_oauth import client_gate, configured_oauth

bundle = Bundle(ROOT / "bundle", ROOT / "bin/duckdb")
from runtime_federation import configured_federation, request_federation

federation = configured_federation(ROOT, os.environ)
oauth = configured_oauth(os.environ)
security = preview_security(oauth.issuer.removeprefix("https://") if oauth else os.environ.get("VERCEL_URL", ""))
journal = None
revision = None
sender = None
if (ROOT / "journal").is_dir():
    sys.path.insert(0, str(ROOT / "journal"))
    from runtime_journal import configured_journal
    journal = configured_journal()
    from preview_trace import configured_sender
    sender = configured_sender()
    revision = (ROOT / "journal/revision.txt").read_text().strip()


async def _app(scope, receive, send):
    if scope["type"] != "http":
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif message["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        return
    server = create_app(bundle, transport_security=security, journal=journal, revision=revision, sender=sender, federation=request_federation(federation, os.environ, scope.get("headers", ())))
    async with server.router.lifespan_context(server):
        await server(scope, receive, send)


app = client_gate(_app, os.environ)
