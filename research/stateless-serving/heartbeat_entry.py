"""Vercel private scheduled-function adapter (no public route)."""
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for name in ("", "src", "canary", "journal"):
    sys.path.insert(0, str(ROOT / name))

from heartbeat import execute_heartbeat, valid_dispatch


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if not valid_dispatch(self.headers):
            self.send_error(400, "Invalid schedule event")
            return
        receipt = execute_heartbeat(self.headers["ce-id"])
        self.send_response(200 if receipt["status"] == "PASS" else 503)
        self.send_header("Content-Length", "0")
        self.end_headers()
