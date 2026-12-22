"""Application controller and Week 2 lobby integration for Connect Four Online."""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from tkinter import messagebox
from typing import Any, Callable

# Allow launching via `python client_python/main.py` from repo root
_CLIENT_DIR = Path(__file__).resolve().parent
if str(_CLIENT_DIR) not in sys.path:
    sys.path.insert(0, str(_CLIENT_DIR))

import customtkinter as ctk

from gui_auth import AuthFrame
from gui_board import BoardFrame
from gui_lobby import LobbyFrame
from gui_replay import ReplayFrame
from network_client import NetworkClient
from protocol_const import (
    BOT_ELOS,
    CMD_GET_GAME,
    CMD_LOGOUT,
    DEFAULT_ELO,
    DEFAULT_HOST,
    DEFAULT_PORT,
    EVT_CHALLENGED,
    EVT_CHALLENGE_DECLINED,
    EVT_CHALLENGE_EXPIRED,
    EVT_GAME_START,
    EVT_REMATCH_DECLINED,
    EVT_REMATCH_OFFERED,
    EVT_ROOM_JOINED,
    EVT_ROOM_LEFT,
    EVT_STATUS_CHANGE,
    format_error_message,
)


class ConnectFourApp(ctk.CTk):
    """Main Tkinter window owning NetworkClient polling and frame switching."""

    POLL_INTERVAL_MS = 50

    def __init__(self, *, show_server_fields: bool = False) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Connect Four Online — Group 10")
        self.geometry("1040x680")
        self.minsize(880, 580)

        self.client = NetworkClient()
        self.current_user: str | None = None
        self.current_elo: int = DEFAULT_ELO
        self.connected_host: str = DEFAULT_HOST
        self.connected_port: int = DEFAULT_PORT
        self.last_game_start: dict[str, Any] | None = None

        self._voluntary_logout = False
        self._poll_after_id: str | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.frames: dict[str, ctk.CTkFrame] = {
            "auth": AuthFrame(
                self,
                app=self,
                on_login_success=self.on_login_success,
                show_server_fields=show_server_fields,
            ),
            "lobby": LobbyFrame(self, app=self),
            "board": BoardFrame(self, app=self),
            "replay": ReplayFrame(self, app=self),
        }
        self._active_frame_name = ""
        self.show_frame("auth")

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._poll_after_id = self.after(self.POLL_INTERVAL_MS, self._poll_queue)

    def show_frame(self, name: str) -> None:
        """Raise the requested screen and hide the previous one."""
        if self._active_frame_name and self._active_frame_name in self.frames:
            self.frames[self._active_frame_name].grid_forget()
        self._active_frame_name = name
        self.frames[name].grid(row=0, column=0, sticky="nsew")

    def ensure_connected(
        self,
        host: str,
        port: int,
        on_ready: Callable[[], None],
        on_fail: Callable[[str], None],
    ) -> None:
        """Connect to ``host:port`` on a worker thread without blocking UI."""
        if (
            self.client.connected
            and self.client.host == host
            and self.client.port == port
        ):
            on_ready()
            return

        if self.client.connected:
            self.client.close(expected=True)

        def worker() -> None:
            try:
                self.client.connect(host=host, port=port, timeout=5.0)
            except OSError as exc:
                err_msg = f"Không thể kết nối tới {host}:{port} ({exc})."
                self.after(0, lambda: self.winfo_exists() and on_fail(err_msg))
                return
            self.after(0, lambda: self.winfo_exists() and on_ready())

        threading.Thread(target=worker, name="connect-four-dialer", daemon=True).start()

    def on_login_success(self, username: str, elo: int, host: str, port: int) -> None:
        self.current_user = username
        self.current_elo = elo
        self.connected_host = host
        self.connected_port = port
        self.last_game_start = None
        self._voluntary_logout = False
        self.client.set_logged_in(True)

        lobby_frame = self.frames["lobby"]
        assert isinstance(lobby_frame, LobbyFrame)
        lobby_frame.set_session(username, elo, host, port)
        self.show_frame("lobby")

    def on_game_start(self, msg: dict[str, Any]) -> None:
        """Switch to BoardFrame and initialize board state from GAME_START."""
        replay_frame = self.frames.get("replay")
        if isinstance(replay_frame, ReplayFrame):
            replay_frame.cleanup()

        self.last_game_start = dict(msg)
        opponent = str(msg.get("opponent", "Đối thủ"))
        opp_elo: int | None = None
        lobby_frame = self.frames.get("lobby")
        if isinstance(lobby_frame, LobbyFrame):
            lobby_frame.sync_state_for_game_start()
            opp_info = lobby_frame.players_data.get(opponent)
            if isinstance(opp_info, dict) and isinstance(opp_info.get("elo"), int):
                opp_elo = int(opp_info["elo"])
        if opp_elo is None and opponent in BOT_ELOS:
            opp_elo = BOT_ELOS[opponent]

        board_frame = self.frames["board"]
        assert isinstance(board_frame, BoardFrame)
        board_frame.start_match(
            msg,
            my_username=self.current_user or "",
            my_elo=self.current_elo,
            opp_elo=opp_elo,
        )
        self.show_frame("board")

    def on_game_over_elo_update(self, new_elo: int) -> None:
        """Update cached ELO immediately when GAME_OVER arrives."""
        self.current_elo = new_elo

    def return_to_lobby(self) -> None:
        """Clean up BoardFrame and return to LobbyFrame with refreshed data."""
        board_frame = self.frames.get("board")
        if isinstance(board_frame, BoardFrame):
            board_frame.cleanup()

        lobby_frame = self.frames.get("lobby")
        if isinstance(lobby_frame, LobbyFrame):
            lobby_frame.return_from_match(new_elo=self.current_elo)
        self.show_frame("lobby")

    def open_replay(
        self,
        game_id: int,
        *,
        return_to: str = "lobby",
        on_err: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        """Fetch game moves via ``CMD_GET_GAME`` and open ``ReplayFrame``."""
        if not self.client.connected:
            return
        try:
            self.client.send_command(
                CMD_GET_GAME,
                {"game_id": game_id},
                on_ok=lambda msg: self._on_get_game_ok(msg, return_to=return_to),
                on_err=on_err or self._show_error,
            )
        except ConnectionError as exc:
            messagebox.showerror("Thông báo lỗi", f"Không thể tải dữ liệu ván đấu: {exc}")

    def _on_get_game_ok(self, msg: dict[str, Any], *, return_to: str) -> None:
        lobby_frame = self.frames.get("lobby")
        if isinstance(lobby_frame, LobbyFrame):
            for modal in list(lobby_frame._active_modals):
                close_fn = getattr(modal, "close_safely", None)
                if callable(close_fn):
                    close_fn()

        replay_frame = self.frames.get("replay")
        assert isinstance(replay_frame, ReplayFrame)
        try:
            replay_frame.load_game(msg, return_to=return_to)
        except ValueError as exc:
            messagebox.showerror("Lỗi dữ liệu Replay", str(exc))
            return
        self.show_frame("replay")

    def close_replay(self, target_frame: str = "lobby") -> None:
        """Clean up ``ReplayFrame`` and return to ``target_frame``."""
        replay_frame = self.frames.get("replay")
        if isinstance(replay_frame, ReplayFrame):
            replay_frame.cleanup()

        if target_frame == "lobby":
            lobby_frame = self.frames.get("lobby")
            if isinstance(lobby_frame, LobbyFrame):
                lobby_frame.refresh_players()
                lobby_frame.refresh_rooms()
        if target_frame in self.frames:
            self.show_frame(target_frame)
        else:
            self.show_frame("lobby")

    def logout(self) -> None:
        """Send LOGOUT to server and return cleanly to AuthFrame."""
        if self._voluntary_logout:
            return
        if not self.client.connected:
            self._finish_logout()
            return

        self._voluntary_logout = True
        self.client.set_logged_in(False)
        try:
            self.client.send_command(
                CMD_LOGOUT,
                on_ok=lambda _m: self._finish_logout(),
                on_err=lambda _m: self._finish_logout(),
            )
        except ConnectionError:
            self._finish_logout()

    def _cleanup_all_frames(self) -> None:
        replay_frame = self.frames.get("replay")
        if isinstance(replay_frame, ReplayFrame):
            replay_frame.cleanup()
        board_frame = self.frames.get("board")
        if isinstance(board_frame, BoardFrame):
            board_frame.cleanup()
        lobby_frame = self.frames.get("lobby")
        if isinstance(lobby_frame, LobbyFrame):
            lobby_frame.cleanup()

    def _finish_logout(self) -> None:
        self._cleanup_all_frames()

        self.client.close(expected=True)
        self.client.clear_queue()
        self.current_user = None
        self.current_elo = DEFAULT_ELO
        self.last_game_start = None
        self._voluntary_logout = False
        auth_frame = self.frames["auth"]
        assert isinstance(auth_frame, AuthFrame)
        auth_frame.reset_state("Đã đăng xuất.", is_error=False)
        self.show_frame("auth")

    def _route_server_event(self, msg: dict[str, Any]) -> None:
        """Dispatch server push events to the appropriate active and background frames."""
        evt = msg.get("type")
        board_frame = self.frames.get("board")
        lobby_frame = self.frames.get("lobby")
        replay_frame = self.frames.get("replay")

        if self._active_frame_name == "replay":
            if evt == EVT_GAME_START:
                self.on_game_start(msg)
                return
            if evt in (EVT_REMATCH_OFFERED, EVT_REMATCH_DECLINED):
                if (
                    isinstance(replay_frame, ReplayFrame)
                    and replay_frame._return_to == "board"
                    and isinstance(board_frame, BoardFrame)
                    and board_frame.game_over
                ):
                    board_frame.on_server_event(msg)
                return
            if evt in (
                EVT_STATUS_CHANGE,
                EVT_CHALLENGED,
                EVT_CHALLENGE_EXPIRED,
                EVT_CHALLENGE_DECLINED,
                EVT_ROOM_JOINED,
                EVT_ROOM_LEFT,
            ):
                if isinstance(lobby_frame, LobbyFrame):
                    lobby_frame.on_server_event(msg)
            return

        if self._active_frame_name == "board":
            if evt == EVT_GAME_START:
                self.on_game_start(msg)
                return
            if isinstance(board_frame, BoardFrame):
                board_frame.on_server_event(msg)
            if isinstance(lobby_frame, LobbyFrame):
                if evt == EVT_STATUS_CHANGE:
                    lobby_frame.on_server_event(msg)
                elif (
                    isinstance(board_frame, BoardFrame)
                    and board_frame.game_over
                    and evt in (EVT_CHALLENGED, EVT_CHALLENGE_EXPIRED, EVT_CHALLENGE_DECLINED)
                ):
                    lobby_frame.on_server_event(msg)
            return

        active_frame = self.frames.get(self._active_frame_name)
        handler = getattr(active_frame, "on_server_event", None)
        if callable(handler):
            handler(msg)

    def _poll_queue(self) -> None:
        while not self.client.recv_queue.empty():
            msg = self.client.recv_queue.get_nowait()
            if msg.get("_internal") == "DISCONNECTED":
                self._on_disconnected(msg)
                continue

            default_err = None if self._voluntary_logout else self._show_error
            if self.client.dispatch(msg, default_on_err=default_err):
                continue

            if not self._voluntary_logout:
                self._route_server_event(msg)

        if self.winfo_exists():
            self._poll_after_id = self.after(self.POLL_INTERVAL_MS, self._poll_queue)

    def _on_disconnected(self, msg: dict[str, Any]) -> None:
        expected = bool(msg.get("expected")) or self._voluntary_logout
        was_logged_in = self.current_user is not None
        self.current_user = None
        self.current_elo = DEFAULT_ELO
        self.last_game_start = None
        self.client.set_logged_in(False)

        if self._voluntary_logout:
            self._finish_logout()
            return

        if expected:
            return

        self._cleanup_all_frames()

        reason = msg.get("reason") or "Mất kết nối tới máy chủ."
        auth_frame = self.frames["auth"]
        assert isinstance(auth_frame, AuthFrame)
        auth_frame.reset_state(f"Mất kết nối: {reason}", is_error=True)
        self.show_frame("auth")
        if was_logged_in:
            messagebox.showwarning("Mất kết nối", f"Kết nối tới máy chủ đã bị ngắt.\n{reason}")

    def _show_error(self, msg: dict[str, Any]) -> None:
        text = format_error_message(msg.get("code"), msg.get("reason"))
        messagebox.showerror("Thông báo lỗi", text)

    def _on_close(self) -> None:
        if self._poll_after_id is not None:
            try:
                self.after_cancel(self._poll_after_id)
            except Exception:
                pass
            self._poll_after_id = None

        self._cleanup_all_frames()

        self.client.close(expected=True)
        self.destroy()


def main() -> None:
    app = ConnectFourApp()
    app.mainloop()


if __name__ == "__main__":
    main()
