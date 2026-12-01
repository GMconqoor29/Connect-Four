"""Threaded TCP/NDJSON v2.1 client for Connect Four Online."""

from __future__ import annotations

import itertools
import json
import queue
import socket
import threading
from typing import Any, Callable

from protocol_const import (
    CMD_PING,
    DEFAULT_HOST,
    DEFAULT_PORT,
    ERR_SERVER_ERROR,
    MAX_LINE_BYTES,
    MSG_TYPE_ERR,
    MSG_TYPE_OK,
    PING_INTERVAL_SEC,
    RECV_BUF_SIZE,
)

ResponseCallback = Callable[[dict[str, Any]], None]


class NetworkClient:
    """Socket-owning client with dedicated reader and heartbeat threads.

    The UI thread submits commands via :meth:`send_command`, polls
    :attr:`recv_queue` periodically, and dispatches ``OK``/``ERR`` replies
    through :meth:`dispatch`.
    """

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        ping_interval: float = PING_INTERVAL_SEC,
    ) -> None:
        self.host = host
        self.port = port
        self.ping_interval = ping_interval

        self.recv_queue: queue.Queue[dict[str, Any]] = queue.Queue()
        self.send_lock = threading.Lock()
        self.pending: dict[int, tuple[ResponseCallback | None, ResponseCallback | None]] = {}
        self._received_reply_ids: set[int] = set()

        self._pending_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._ids = itertools.count(1)

        self._socket: socket.socket | None = None
        self._connected = threading.Event()
        self._logged_in = threading.Event()
        self._stop_event = threading.Event()
        self._disconnect_notified = False

        self._reader_thread: threading.Thread | None = None
        self._ping_thread: threading.Thread | None = None

    @property
    def connected(self) -> bool:
        """Return True while the TCP connection is active."""
        return self._connected.is_set()

    @property
    def is_logged_in(self) -> bool:
        """Return True when the session has completed LOGIN authentication."""
        return self._logged_in.is_set()

    def set_logged_in(self, logged_in: bool) -> None:
        """Track session authentication state (PING runs from connect regardless)."""
        if logged_in:
            self._logged_in.set()
        else:
            self._logged_in.clear()

    def connect(
        self,
        host: str | None = None,
        port: int | None = None,
        timeout: float = 5.0,
    ) -> None:
        """Open a TCP connection and start reader and PING worker threads."""
        if self._reader_thread and self._reader_thread.is_alive():
            raise RuntimeError("client is already connected")

        if host is not None:
            self.host = host
        if port is not None:
            self.port = port

        sock = socket.create_connection((self.host, self.port), timeout=timeout)
        sock.settimeout(None)

        with self._pending_lock:
            self._received_reply_ids.clear()

        with self._state_lock:
            self._socket = sock
            self._stop_event.clear()
            self._disconnect_notified = False
            self._logged_in.clear()
            self._connected.set()

        self._reader_thread = threading.Thread(
            target=self._reader_loop,
            args=(sock,),
            name="connect-four-reader",
            daemon=True,
        )
        self._ping_thread = threading.Thread(
            target=self._ping_loop,
            name="connect-four-ping",
            daemon=True,
        )
        self._reader_thread.start()
        self._ping_thread.start()

    def send_command(
        self,
        cmd_type: str,
        payload: dict[str, Any] | None = None,
        on_ok: ResponseCallback | None = None,
        on_err: ResponseCallback | None = None,
    ) -> int:
        """Serialize and send an NDJSON command with thread-safe framing."""
        if not self.connected:
            raise ConnectionError("Chưa kết nối tới máy chủ.")

        message: dict[str, Any] = dict(payload) if payload else {}
        message["type"] = cmd_type

        with self.send_lock:
            sock = self._socket
            if sock is None or not self.connected:
                raise ConnectionError("Kết nối đã đóng.")

            cmd_id = next(self._ids)
            message["id"] = cmd_id
            encoded = (
                json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                + b"\n"
            )
            if len(encoded) > MAX_LINE_BYTES:
                raise ValueError(f"Thông điệp gửi vượt quá {MAX_LINE_BYTES} byte.")

            if on_ok is not None or on_err is not None:
                with self._pending_lock:
                    self.pending[cmd_id] = (on_ok, on_err)

            try:
                sock.sendall(encoded)
            except OSError as exc:
                with self._pending_lock:
                    self.pending.pop(cmd_id, None)
                self._handle_disconnect(str(exc), expected=False)
                raise ConnectionError(str(exc)) from exc

        return cmd_id

    def dispatch(
        self,
        message: dict[str, Any],
        default_on_err: ResponseCallback | None = None,
    ) -> bool:
        """Invoke callback for OK/ERR responses on the UI thread.

        Returns True if ``message`` was an OK/ERR response, False for server events.
        """
        msg_type = message.get("type")
        if msg_type not in (MSG_TYPE_OK, MSG_TYPE_ERR):
            return False

        request_id = message.get("id")
        on_ok: ResponseCallback | None = None
        on_err: ResponseCallback | None = None
        if isinstance(request_id, int) and not isinstance(request_id, bool):
            with self._pending_lock:
                on_ok, on_err = self.pending.pop(request_id, (None, None))
                self._received_reply_ids.discard(request_id)

        if msg_type == MSG_TYPE_OK:
            if on_ok is not None:
                on_ok(message)
        else:
            if on_err is not None:
                on_err(message)
            elif default_on_err is not None:
                default_on_err(message)

        return True

    def close(self, *, expected: bool = True) -> None:
        """Close the socket and stop background worker threads."""
        self._stop_event.set()
        self._handle_disconnect(None if expected else "closed", expected=expected)

        current = threading.current_thread()
        for thread in (self._reader_thread, self._ping_thread):
            if thread is not None and thread is not current and thread.is_alive():
                thread.join(timeout=1.0)
        self._reader_thread = None
        self._ping_thread = None

    def clear_queue(self) -> None:
        """Discard queued messages and pending callbacks after a voluntary close."""
        with self._pending_lock:
            self.pending.clear()
            self._received_reply_ids.clear()
        while True:
            try:
                self.recv_queue.get_nowait()
            except queue.Empty:
                break

    def _ping_loop(self) -> None:
        while not self._stop_event.wait(self.ping_interval):
            if not self.connected:
                continue
            try:
                self.send_command(CMD_PING)
            except (ConnectionError, OSError, ValueError):
                break

    def _reader_loop(self, sock: socket.socket) -> None:
        buffer = bytearray()
        reason: str | None = None
        try:
            while not self._stop_event.is_set():
                chunk = sock.recv(RECV_BUF_SIZE)
                if not chunk:
                    reason = "Máy chủ đã đóng kết nối."
                    break
                buffer.extend(chunk)
                while b"\n" in buffer:
                    raw_line, _, remainder = buffer.partition(b"\n")
                    buffer = bytearray(remainder)
                    if len(raw_line) + 1 > MAX_LINE_BYTES:
                        raise ValueError("Thông điệp từ máy chủ vượt quá 4096 byte.")
                    stripped = raw_line.rstrip(b"\r")
                    if not stripped:
                        continue
                    parsed = json.loads(stripped.decode("utf-8"))
                    if not isinstance(parsed, dict) or not isinstance(parsed.get("type"), str):
                        raise ValueError("Thông điệp từ máy chủ không đúng định dạng JSON object.")
                    msg_type = parsed.get("type")
                    request_id = parsed.get("id")
                    if (
                        msg_type in (MSG_TYPE_OK, MSG_TYPE_ERR)
                        and isinstance(request_id, int)
                        and not isinstance(request_id, bool)
                    ):
                        with self._pending_lock:
                            self._received_reply_ids.add(request_id)
                    self.recv_queue.put(parsed)
                if len(buffer) >= MAX_LINE_BYTES:
                    raise ValueError("Thông điệp chưa kết thúc dòng vượt quá 4096 byte.")
        except (OSError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
            if not self._stop_event.is_set():
                reason = str(exc)
        finally:
            expected = self._stop_event.is_set()
            self._stop_event.set()
            self._handle_disconnect(None if expected else (reason or "Mất kết nối."), expected=expected)

    def _handle_disconnect(self, reason: str | None, *, expected: bool) -> None:
        with self._state_lock:
            already_notified = self._disconnect_notified
            self._disconnect_notified = True
            self._connected.clear()
            self._logged_in.clear()
            sock = self._socket
            self._socket = None

        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

        if already_notified:
            return

        err_reason = reason or "disconnected"
        synthetic_errors: list[dict[str, Any]] = []
        with self._pending_lock:
            pending_items = list(self.pending.items())
            received_ids = set(self._received_reply_ids)
            self.pending.clear()
            self._received_reply_ids.clear()

            for cmd_id, (on_ok, on_err) in pending_items:
                if on_ok is None and on_err is None:
                    continue
                if cmd_id in received_ids:
                    # Keep callback so dispatch() can process the already-queued OK/ERR reply.
                    self.pending[cmd_id] = (on_ok, on_err)
                elif not expected:
                    self.pending[cmd_id] = (on_ok, on_err)
                    synthetic_errors.append(
                        {
                            "type": MSG_TYPE_ERR,
                            "id": cmd_id,
                            "code": ERR_SERVER_ERROR,
                            "reason": err_reason,
                        }
                    )

        for err_msg in synthetic_errors:
            self.recv_queue.put(err_msg)

        self.recv_queue.put(
            {
                "_internal": "DISCONNECTED",
                "reason": reason,
                "expected": expected,
            }
        )
