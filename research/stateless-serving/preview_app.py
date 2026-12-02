"""Research ASGI entrypoint; deployment protection is mandatory.
Each HTTP invocation owns its MCP lifespan, including on hosts without
ASGI startup events. No long-lived sessions or external backend credentials.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "canary"))
from canary import Bundle, create_app

bundle = Bundle(ROOT / "bundle", ROOT / "bin/duckdb")


async def app(scope, receive, send):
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
    server = create_app(bundle)
    async with server.router.lifespan_context(server):
        await server(scope, receive, send)
