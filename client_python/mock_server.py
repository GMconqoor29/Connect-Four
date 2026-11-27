"""Stateful NDJSON v2.0 TCP mock server for developing and testing client_python."""

from __future__ import annotations

import argparse
import json
import socket
import socketserver
import threading
from dataclasses import dataclass
from typing import Any

from protocol_const import (
    ALL_COMMANDS,
    BOT_EASY_ELO,
    BOT_HARD_ELO,
    BOT_MEDIUM_ELO,
    BOT_USER_EASY,
    BOT_USER_HARD,
    BOT_USER_MEDIUM,
    CMD_CHANGEPASS,
    CMD_LIST_PLAYERS,
    CMD_LIST_ROOMS,
    CMD_LOGIN,
    CMD_LOGOUT,
    CMD_PING,
    CMD_PROFILE,
    CMD_REGISTER,
    DEFAULT_ELO,
    DEFAULT_HOST,
    DEFAULT_PORT,
    ERR_ALREADY_LOGGED_IN,
    ERR_BAD_ARGUMENTS,
    ERR_BAD_CREDENTIALS,
    ERR_INVALID_STATE,
    ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT,
    ERR_LINE_TOO_LONG,
    ERR_MALFORMED_JSON,
    ERR_PLAYER_NOT_FOUND,
    ERR_UNKNOWN_COMMAND,
    ERR_USERNAME_TAKEN,
    ERR_WRONG_OLD_PASSWORD,
    ERROR_REASONS,
    MAX_LINE_BYTES,
    MAX_LIST_PLAYERS_LIMIT,
    MSG_TYPE_ERR,
    MSG_TYPE_OK,
    STATUS_IDLE,
    has_bot_prefix,
    is_valid_password,
    is_valid_username,
)


@dataclass
class MockUser:
    """In-memory user record mirroring PostgreSQL ``users`` columns."""

    username: str
    password: str | None
    elo: int = DEFAULT_ELO
    wins: int = 0
    losses: int = 0
    draws: int = 0
    bot_wins: int = 0
    bot_losses: int = 0
    bot_draws: int = 0
    is_bot: bool = False


class MockState:
    """Thread-safe shared state across connected mock client handlers."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.users: dict[str, MockUser] = {
            "hieu": MockUser(username="hieu", password="123456"),
            "hao": MockUser(username="hao", password="123456"),
            BOT_USER_EASY: MockUser(username=BOT_USER_EASY, password=None, elo=BOT_EASY_ELO, is_bot=True),
            BOT_USER_MEDIUM: MockUser(username=BOT_USER_MEDIUM, password=None, elo=BOT_MEDIUM_ELO, is_bot=True),
            BOT_USER_HARD: MockUser(username=BOT_USER_HARD, password=None, elo=BOT_HARD_ELO, is_bot=True),
        }
        self.active_sessions: dict[str, str] = {}


def _ok(cmd_id: int, cmd: str, **fields: Any) -> dict[str, Any]:
    return {"type": MSG_TYPE_OK, "id": cmd_id, "cmd": cmd, **fields}


def _err(cmd_id: int | None, code: int) -> dict[str, Any]:
    return {
        "type": MSG_TYPE_ERR,
        "id": cmd_id,
        "code": code,
        "reason": ERROR_REASONS.get(code, "unknown_error"),
    }


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class MockHandler(socketserver.BaseRequestHandler):
    """Per-connection NDJSON v2.0 handler implementing framing and Week 1 auth."""

    def setup(self) -> None:
        self.state: MockState = self.server.state  # type: ignore[attr-defined]
        self.username: str | None = None
        self._send_lock = threading.Lock()
        if hasattr(self.server, "register_connection"):
            self.server.register_connection(self.request)  # type: ignore[attr-defined]

    def handle(self) -> None:
        buffer = bytearray()
        discarding_oversized = False
        try:
            while True:
                chunk = self.request.recv(MAX_LINE_BYTES)
                if not chunk:
                    break

                if discarding_oversized:
                    newline_idx = chunk.find(b"\n")
                    if newline_idx == -1:
                        continue
                    discarding_oversized = False
                    chunk = chunk[newline_idx + 1 :]
                    if not chunk:
                        continue

                buffer.extend(chunk)
                while b"\n" in buffer:
                    raw_line, _, remainder = buffer.partition(b"\n")
                    buffer = bytearray(remainder)
                    if len(raw_line) + 1 > MAX_LINE_BYTES:
                        self._send_json(_err(None, ERR_LINE_TOO_LONG))
                        continue
                    stripped = raw_line.rstrip(b"\r")
                    if not stripped:
                        continue
                    should_close = self._process_line(stripped)
                    if should_close:
                        return

                if len(buffer) >= MAX_LINE_BYTES:
                    buffer.clear()
                    discarding_oversized = True
                    self._send_json(_err(None, ERR_LINE_TOO_LONG))
        except OSError:
            pass
        finally:
            self._cleanup_session()
            if hasattr(self.server, "unregister_connection"):
                self.server.unregister_connection(self.request)  # type: ignore[attr-defined]

    def _cleanup_session(self) -> None:
        if self.username is not None:
            with self.state.lock:
                self.state.active_sessions.pop(self.username, None)
            self.username = None

    def _send_json(self, obj: dict[str, Any]) -> None:
        payload = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"
        with self._send_lock:
            self.request.sendall(payload)

    def _process_line(self, raw_line: bytes) -> bool:
        """Process one NDJSON line. Returns True if connection should close after reply."""
        try:
            request = json.loads(raw_line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(_err(None, ERR_MALFORMED_JSON))
            return False

        if not isinstance(request, dict):
            self._send_json(_err(None, ERR_MALFORMED_JSON))
            return False

        cmd_id = request.get("id")
        if not _is_strict_int(cmd_id):
            self._send_json(_err(None, ERR_MALFORMED_JSON))
            return False
        if cmd_id <= 0:
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return False

        cmd_type = request.get("type")
        if not isinstance(cmd_type, str) or not cmd_type:
            self._send_json(_err(cmd_id, ERR_MALFORMED_JSON))
            return False

        if cmd_type not in ALL_COMMANDS:
            self._send_json(_err(cmd_id, ERR_UNKNOWN_COMMAND))
            return False

        if cmd_type == CMD_PING:
            self._send_json(_ok(cmd_id, CMD_PING))
            return False

        if self.username is None:
            if cmd_type == CMD_REGISTER:
                self._handle_register(cmd_id, request)
                return False
            if cmd_type == CMD_LOGIN:
                self._handle_login(cmd_id, request)
                return False
            self._send_json(_err(cmd_id, ERR_INVALID_STATE))
            return False

        if cmd_type == CMD_LOGOUT:
            self._send_json(_ok(cmd_id, CMD_LOGOUT))
            self._cleanup_session()
            return True
        if cmd_type == CMD_CHANGEPASS:
            self._handle_changepass(cmd_id, request)
            return False
        if cmd_type == CMD_PROFILE:
            self._handle_profile(cmd_id, request)
            return False
        if cmd_type == CMD_LIST_PLAYERS:
            self._handle_list_players(cmd_id)
            return False
        if cmd_type == CMD_LIST_ROOMS:
            self._send_json(_ok(cmd_id, CMD_LIST_ROOMS, rooms=[]))
            return False

        self._send_json(_err(cmd_id, ERR_INVALID_STATE))
        return False

    def _handle_register(self, cmd_id: int, request: dict[str, Any]) -> None:
        user = request.get("user")
        password = request.get("pass")
        if not isinstance(user, str) or not isinstance(password, str):
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return
        if not is_valid_username(user) or not is_valid_password(password):
            self._send_json(_err(cmd_id, ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT))
            return
        if has_bot_prefix(user):
            self._send_json(_err(cmd_id, ERR_USERNAME_TAKEN))
            return
        with self.state.lock:
            if user in self.state.users:
                self._send_json(_err(cmd_id, ERR_USERNAME_TAKEN))
                return
            self.state.users[user] = MockUser(username=user, password=password)
        self._send_json(_ok(cmd_id, CMD_REGISTER))

    def _handle_login(self, cmd_id: int, request: dict[str, Any]) -> None:
        user = request.get("user")
        password = request.get("pass")
        if not isinstance(user, str) or not isinstance(password, str):
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return
        if not is_valid_username(user) or not is_valid_password(password):
            self._send_json(_err(cmd_id, ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT))
            return

        with self.state.lock:
            record = self.state.users.get(user)
            if record is None or record.is_bot or record.password != password:
                self._send_json(_err(cmd_id, ERR_BAD_CREDENTIALS))
                return
            if user in self.state.active_sessions:
                self._send_json(_err(cmd_id, ERR_ALREADY_LOGGED_IN))
                return
            self.state.active_sessions[user] = STATUS_IDLE
            self.username = user
            elo = record.elo

        self._send_json(_ok(cmd_id, CMD_LOGIN, elo=elo))

    def _handle_changepass(self, cmd_id: int, request: dict[str, Any]) -> None:
        old_pass = request.get("old")
        new_pass = request.get("new")
        if not isinstance(old_pass, str) or not isinstance(new_pass, str):
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return
        if not is_valid_password(old_pass) or not is_valid_password(new_pass):
            self._send_json(_err(cmd_id, ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT))
            return

        assert self.username is not None
        with self.state.lock:
            record = self.state.users.get(self.username)
            if record is None or record.password != old_pass:
                self._send_json(_err(cmd_id, ERR_WRONG_OLD_PASSWORD))
                return
            record.password = new_pass

        self._send_json(_ok(cmd_id, CMD_CHANGEPASS))

    def _handle_profile(self, cmd_id: int, request: dict[str, Any]) -> None:
        target = request.get("user", self.username)
        if not isinstance(target, str) or not target:
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return

        with self.state.lock:
            record = self.state.users.get(target)
            if record is None:
                self._send_json(_err(cmd_id, ERR_PLAYER_NOT_FOUND))
                return
            profile = {
                "user": record.username,
                "elo": record.elo,
                "wins": record.wins,
                "losses": record.losses,
                "draws": record.draws,
                "bot_wins": record.bot_wins,
                "bot_losses": record.bot_losses,
                "bot_draws": record.bot_draws,
            }

        self._send_json(_ok(cmd_id, CMD_PROFILE, **profile))

    def _handle_list_players(self, cmd_id: int) -> None:
        with self.state.lock:
            players = [
                {
                    "user": uname,
                    "elo": self.state.users[uname].elo if uname in self.state.users else DEFAULT_ELO,
                    "status": status,
                }
                for uname, status in list(self.state.active_sessions.items())[:MAX_LIST_PLAYERS_LIMIT]
            ]
        self._send_json(_ok(cmd_id, CMD_LIST_PLAYERS, players=players))


class MockServer(socketserver.ThreadingTCPServer):
    """Multi-threaded TCP server holding a shared :class:`MockState`."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass: type[socketserver.BaseRequestHandler] = MockHandler,
        state: MockState | None = None,
    ) -> None:
        self.state = state if state is not None else MockState()
        self._conns_lock = threading.Lock()
        self._connections: set[socket.socket] = set()
        super().__init__(server_address, RequestHandlerClass)

    def register_connection(self, sock: socket.socket) -> None:
        with self._conns_lock:
            self._connections.add(sock)

    def unregister_connection(self, sock: socket.socket) -> None:
        with self._conns_lock:
            self._connections.discard(sock)

    def server_close(self) -> None:
        with self._conns_lock:
            conns = list(self._connections)
            self._connections.clear()
        for sock in conns:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        super().server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    with MockServer((args.host, args.port), MockHandler) as server:
        print(f"Mock server listening on {args.host}:{args.port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
