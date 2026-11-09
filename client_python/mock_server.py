"""Small local protocol mock for developing the Python client and GUI."""

from __future__ import annotations

import argparse
import json
import socketserver
import threading
import time
from typing import Any


def response(command: dict[str, Any]) -> dict[str, Any]:
    kind, request_id = command.get("type"), command.get("id")
    if kind == "REGISTER":
        return {"type": "OK", "id": request_id, "cmd": kind}
    if kind == "LOGIN":
        return {"type": "OK", "id": request_id, "cmd": kind, "elo": 1200}
    if kind == "PING":
        return {"type": "OK", "id": request_id, "cmd": kind}
    if isinstance(kind, str):
        return {"type": "OK", "id": request_id, "cmd": kind}
    return {"type": "ERR", "id": request_id, "code": 107, "reason": "malformed_json"}


class Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        while line := self.rfile.readline(4097):
            if len(line) > 4096 or not line.endswith(b"\n"):
                break
            try:
                request = json.loads(line)
                if not isinstance(request, dict):
                    raise ValueError
                result = response(request)
            except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
                result = {"type": "ERR", "id": None, "code": 107, "reason": "malformed_json"}
            self.wfile.write(json.dumps(result, separators=(",", ":")).encode() + b"\n")
            self.wfile.flush()


class MockServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    with MockServer((args.host, args.port), Handler) as server:
        print(f"Mock server listening on {args.host}:{args.port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
