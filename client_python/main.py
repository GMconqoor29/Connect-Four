"""Application controller and Week 1 placeholder lobby for Connect Four Online."""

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
from network_client import NetworkClient
from protocol_const import (
    CMD_LOGOUT,
    CMD_PROFILE,
    DEFAULT_ELO,
    DEFAULT_HOST,
    DEFAULT_PORT,
    format_error_message,
)


class PlaceholderLobbyFrame(ctk.CTkFrame):
    """Temporary authenticated screen for Week 1 verification before gui_lobby.py."""

    def __init__(self, master: ctk.CTkBaseClass, app: ConnectFourApp) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        card = ctk.CTkFrame(self, width=520, corner_radius=14)
        card.grid(row=0, column=0, padx=24, pady=24)
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Sảnh chờ (Bản tạm Mốc M1)",
            font=ctk.CTkFont(size=22, weight="bold"),
        ).grid(row=0, column=0, padx=28, pady=(24, 6))

        self.info_label = ctk.CTkLabel(
            card,
            text="",
            font=ctk.CTkFont(size=14),
            justify="center",
        )
        self.info_label.grid(row=1, column=0, padx=28, pady=(0, 12))

        ctk.CTkLabel(
            card,
            text=(
                "Kết nối TCP/NDJSON đang hoạt động và tự động gửi PING mỗi 15 giây.\n"
                "Giao diện Sảnh chờ đầy đủ (gui_lobby.py) sẽ được ghép ở Tuần 2."
            ),
            font=ctk.CTkFont(size=12),
            text_color=("gray45", "gray65"),
            justify="center",
        ).grid(row=2, column=0, padx=28, pady=(0, 16))

        self.profile_box = ctk.CTkLabel(
            card,
            text="",
            font=ctk.CTkFont(size=13),
            justify="left",
            text_color="#93C5FD",
        )
        self.profile_box.grid(row=3, column=0, padx=28, pady=(0, 16))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=4, column=0, padx=28, pady=(0, 24), sticky="ew")
        btn_row.grid_columnconfigure((0, 1), weight=1)

        self.profile_btn = ctk.CTkButton(
            btn_row,
            text="Xem hồ sơ (PROFILE)",
            height=38,
            command=self._fetch_profile,
        )
        self.profile_btn.grid(row=0, column=0, padx=(0, 8), sticky="ew")

        self.logout_btn = ctk.CTkButton(
            btn_row,
            text="Đăng xuất (LOGOUT)",
            height=38,
            fg_color="#DC2626",
            hover_color="#B91C1C",
            command=self.app.logout,
        )
        self.logout_btn.grid(row=0, column=1, padx=(8, 0), sticky="ew")

    def set_session(self, username: str, elo: int, host: str, port: int) -> None:
        self.info_label.configure(
            text=f"Người chơi: {username}   |   ELO: {elo}\nMáy chủ: {host}:{port}"
        )
        self.profile_box.configure(text="")

    def _fetch_profile(self) -> None:
        if not self.app.client.connected:
            return
        self.profile_btn.configure(state="disabled")
        try:
            self.app.client.send_command(
                CMD_PROFILE,
                on_ok=self._on_profile_ok,
                on_err=self._on_profile_err,
            )
        except ConnectionError as exc:
            self.profile_btn.configure(state="normal")
            self.profile_box.configure(text=f"Lỗi kết nối: {exc}", text_color="#F87171")

    def _on_profile_ok(self, msg: dict[str, Any]) -> None:
        self.profile_btn.configure(state="normal")
        text = (
            f"Hồ sơ: {msg.get('user')} — ELO {msg.get('elo')}\n"
            f"PvP: {msg.get('wins', 0)}T / {msg.get('losses', 0)}B / {msg.get('draws', 0)}H   |   "
            f"vs Bot: {msg.get('bot_wins', 0)}T / {msg.get('bot_losses', 0)}B / {msg.get('bot_draws', 0)}H"
        )
        self.profile_box.configure(text=text, text_color="#34D399")

    def _on_profile_err(self, msg: dict[str, Any]) -> None:
        self.profile_btn.configure(state="normal")
        self.profile_box.configure(
            text=format_error_message(msg.get("code"), msg.get("reason")),
            text_color="#F87171",
        )

    def on_server_event(self, _msg: dict[str, Any]) -> None:
        """Hook for future server push events."""


class ConnectFourApp(ctk.CTk):
    """Main Tkinter window owning NetworkClient polling and frame switching."""

    POLL_INTERVAL_MS = 50

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Connect Four Online — Nhóm 11")
        self.geometry("920x640")
        self.minsize(760, 540)

        self.client = NetworkClient()
        self.current_user: str | None = None
        self.current_elo: int = DEFAULT_ELO
        self.connected_host: str = DEFAULT_HOST
        self.connected_port: int = DEFAULT_PORT

        self._voluntary_logout = False
        self._poll_after_id: str | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.frames: dict[str, ctk.CTkFrame] = {
            "auth": AuthFrame(self, app=self, on_login_success=self.on_login_success),
            "lobby": PlaceholderLobbyFrame(self, app=self),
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
        self._voluntary_logout = False
        self.client.set_logged_in(True)

        lobby_frame = self.frames["lobby"]
        assert isinstance(lobby_frame, PlaceholderLobbyFrame)
        lobby_frame.set_session(username, elo, host, port)
        self.show_frame("lobby")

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
        self.client.close(expected=True)
        self.current_user = None
        self.current_elo = DEFAULT_ELO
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
        self.client.set_logged_in(False)

        if self._voluntary_logout:
            self._finish_logout()
            return

        if expected:
            return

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
        self.client.close(expected=True)
        self.destroy()


def main() -> None:
    app = ConnectFourApp()
    app.mainloop()


if __name__ == "__main__":
    main()
