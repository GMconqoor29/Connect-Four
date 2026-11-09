"""Threaded TCP/NDJSON client for Connect Four Online."""

from __future__ import annotations

import itertools
import json
import queue
import socket
import threading
import time
from typing import Any, Callable


class NetworkClient:
    """Socket-owning worker; UI consumes parsed messages from ``incoming``."""

    MAX_LINE_BYTES = 4096
    PING_INTERVAL = 15.0

    def __init__(self, host: str = "localhost", port: int = 5000) -> None:
        self.host, self.port = host, port
        self.incoming: queue.Queue[dict[str, Any]] = queue.Queue()
        self._outgoing: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._callbacks: dict[int, Callable[[dict[str, Any]], None]] = {}
        self._thread: threading.Thread | None = None
        self._socket: socket.socket | None = None
        self._connected = threading.Event()
        self._closed = threading.Event()

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    def connect(self, timeout: float = 5.0) -> None:
        if self._thread and self._thread.is_alive():
            raise RuntimeError("client is already running")
        self._closed.clear()
        self._socket = socket.create_connection((self.host, self.port), timeout=timeout)
        self._socket.settimeout(0.5)
        self._connected.set()
        self._thread = threading.Thread(target=self._run, name="connect-four-network", daemon=True)
        self._thread.start()
        self.incoming.put({"type": "CONNECTION", "connected": True})

    def request(self, command: str, callback: Callable[[dict[str, Any]], None] | None = None,
                **fields: Any) -> int:
        if not self.connected:
            raise ConnectionError("client is not connected")
        request_id = next(self._ids)
        if callback is not None:
            with self._lock:
                self._callbacks[request_id] = callback
        self._outgoing.put({"type": command, "id": request_id, **fields})
        return request_id

    def dispatch(self, message: dict[str, Any]) -> None:
        """Call a pending response callback on the UI thread; events remain caller-owned."""
        request_id = message.get("id")
        if message.get("type") in ("OK", "ERR") and isinstance(request_id, int):
            with self._lock:
                callback = self._callbacks.pop(request_id, None)
            if callback:
                callback(message)

    def close(self) -> None:
        self._closed.set()
        self._outgoing.put(None)
        sock = self._socket
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
        self._socket = None
        self._connected.clear()

    def _run(self) -> None:
        buffer = bytearray()
        next_ping = time.monotonic() + self.PING_INTERVAL
        error: str | None = None
        try:
            while not self._closed.is_set():
                try:
                    outgoing = self._outgoing.get(timeout=min(0.5, max(0.0, next_ping - time.monotonic())))
                except queue.Empty:
                    outgoing = ...
                if outgoing is None:
                    break
                if outgoing is not ...:
                    self._send(outgoing)
                if time.monotonic() >= next_ping:
                    self._send({"type": "PING", "id": next(self._ids)})
                    next_ping = time.monotonic() + self.PING_INTERVAL
                try:
                    data = self._socket.recv(8192) if self._socket else b""
                except socket.timeout:
                    continue
                if not data:
                    raise ConnectionError("server closed the connection")
                buffer.extend(data)
                while b"\n" in buffer:
                    line, _, remainder = buffer.partition(b"\n")
                    buffer = bytearray(remainder)
                    if len(line) + 1 > self.MAX_LINE_BYTES:
                        raise ValueError("server message exceeds 4096 bytes")
                    if not line:
                        continue
                    message = json.loads(line.rstrip(b"\r").decode("utf-8"))
                    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
                        raise ValueError("server message must be a JSON object with a type")
                    self.incoming.put(message)
                if len(buffer) >= self.MAX_LINE_BYTES:
                    raise ValueError("unterminated server message exceeds 4096 bytes")
        except (OSError, ValueError, UnicodeError, json.JSONDecodeError, ConnectionError) as exc:
            if not self._closed.is_set():
                error = str(exc)
        finally:
            self._connected.clear()
            self._closed.set()
            with self._lock:
                callbacks, self._callbacks = self._callbacks, {}
            for request_id in callbacks:
                self.incoming.put({"type": "ERR", "id": request_id, "reason": error or "disconnected"})
            self.incoming.put({"type": "CONNECTION", "connected": False, "error": error})

    def _send(self, message: dict[str, Any]) -> None:
        payload = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"
        if len(payload) > self.MAX_LINE_BYTES:
            raise ValueError("client message exceeds 4096 bytes")
        if self._socket is None:
            raise ConnectionError("socket is closed")
        self._socket.sendall(payload)
