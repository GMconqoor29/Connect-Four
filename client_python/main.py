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
from gui_lobby import LobbyFrame
from network_client import NetworkClient
from protocol_const import (
    CMD_LOGOUT,
    COLOR_RED,
    DEFAULT_ELO,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_TURN_TIME_SEC,
    format_error_message,
)


class ConnectFourApp(ctk.CTk):
    """Main Tkinter window owning NetworkClient polling and frame switching."""

    POLL_INTERVAL_MS = 50

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Connect Four Online — Nhóm 11")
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
            "auth": AuthFrame(self, app=self, on_login_success=self.on_login_success),
            "lobby": LobbyFrame(self, app=self),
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
        """Week 2 M2 hook for GAME_START (replaced by gui_board.py in Week 3)."""
        self.last_game_start = dict(msg)
        game_id = msg.get("game_id", "?")
        opponent = msg.get("opponent", "?")
        color = msg.get("color", COLOR_RED)
        first = bool(msg.get("first", False))
        turn_time = int(msg.get("turn_time", DEFAULT_TURN_TIME_SEC))

        color_vi = "Đỏ (RED)" if color == COLOR_RED else "Vàng (YELLOW)"
        turn_vi = "Đi trước" if first else "Đi sau"
        timer_vi = "Không giới hạn" if turn_time == 0 else f"{turn_time} giây / lượt"

        messagebox.showinfo(
            "Trận đấu bắt đầu (Mốc M2)",
            (
                f"Đã ghép trận thành công!\n\n"
                f"• Mã ván (game_id): #{game_id}\n"
                f"• Đối thủ: {opponent}\n"
                f"• Màu quân: {color_vi} ({turn_vi})\n"
                f"• Thời gian mỗi lượt: {timer_vi}\n\n"
                f"Giao diện Bàn cờ 6×7 (gui_board.py) sẽ được tích hợp ở Tuần 3."
            ),
        )

    def logout(self) -> None:
        """Send LOGOUT to server and return cleanly to AuthFrame."""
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

    def _finish_logout(self) -> None:
        lobby_frame = self.frames.get("lobby")
        if isinstance(lobby_frame, LobbyFrame):
            lobby_frame.cleanup()

        self.client.close(expected=True)
        self.current_user = None
        self.current_elo = DEFAULT_ELO
        self.last_game_start = None
        self._voluntary_logout = False
        auth_frame = self.frames["auth"]
        assert isinstance(auth_frame, AuthFrame)
        auth_frame.reset_state("Đã đăng xuất.", is_error=False)
        self.show_frame("auth")

    def _poll_queue(self) -> None:
        while not self.client.recv_queue.empty():
            msg = self.client.recv_queue.get_nowait()
            if msg.get("_internal") == "DISCONNECTED":
                self._on_disconnected(msg)
                continue

            if self.client.dispatch(msg, default_on_err=self._show_error):
                continue

            active_frame = self.frames.get(self._active_frame_name)
            handler = getattr(active_frame, "on_server_event", None)
            if callable(handler):
                handler(msg)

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

        lobby_frame = self.frames.get("lobby")
        if isinstance(lobby_frame, LobbyFrame):
            lobby_frame.cleanup()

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

        lobby_frame = self.frames.get("lobby")
        if isinstance(lobby_frame, LobbyFrame):
            lobby_frame.cleanup()

        self.client.close(expected=True)
        self.destroy()


def main() -> None:
    app = ConnectFourApp()
    app.mainloop()


if __name__ == "__main__":
    main()
