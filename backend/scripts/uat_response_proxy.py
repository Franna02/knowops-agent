"""Local test proxy: drops exactly one successful confirmation response for one UAT draft.
No credential/body logging; upstream is fixed to loopback. Stop after the UI test.
"""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
CASE = json.loads((ROOT / ".local-tmp/business-uat-demo.json").read_text(encoding="utf-8"))
DRAFT = CASE.get("response_loss_draft_id", CASE["draft_id"])
LOCK = threading.Lock()
DROPPED = False


class Proxy(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle_request(self):
        global DROPPED
        if not self.path.startswith("/") or self.path.startswith("//"):
            self.send_error(400)
            return
        data = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        headers = {
            k: v
            for k, v in self.headers.items()
            if k.lower() not in {"host", "connection", "accept-encoding", "content-length"}
        }
        try:
            with httpx.Client(timeout=110, trust_env=False) as client:
                response = client.request(
                    self.command, "http://127.0.0.1:8000" + self.path, headers=headers, content=data
                )
        except httpx.HTTPError:
            self.send_error(503)
            return
        with LOCK:
            if (
                self.command == "POST"
                and self.path == f"/api/v1/agent/drafts/{DRAFT}/confirm"
                and response.status_code == 200
                and not DROPPED
            ):
                DROPPED = True
                receipt = response.json()
                (ROOT / ".local-tmp/uat-response-lost.json").write_text(
                    json.dumps(receipt), encoding="utf-8"
                )
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()
                return
        self.send_response(response.status_code)
        for name in (
            "content-type",
            "cache-control",
            "content-disposition",
            "x-content-type-options",
        ):
            if name in response.headers:
                self.send_header(name, response.headers[name])
        self.send_header("Content-Length", str(len(response.content)))
        self.end_headers()
        self.wfile.write(response.content)

    do_GET = do_POST = do_PATCH = handle_request


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8001), Proxy).serve_forever()
