"""Lobby screen, presence/rooms lists, and Week 2 modals for Connect Four Online."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

import customtkinter as ctk

from protocol_const import (
    BOT_DIFFICULTY_EASY,
    BOT_DIFFICULTY_HARD,
    BOT_DIFFICULTY_MEDIUM,
    BOT_EASY_ELO,
    BOT_HARD_ELO,
    BOT_MEDIUM_ELO,
    BOT_USERS,
    CHALLENGE_TIMEOUT_SEC,
    CMD_ACCEPT,
    CMD_CHALLENGE,
    CMD_CHANGEPASS,
    CMD_CREATE_ROOM,
    CMD_CANCEL_MATCH,
    CMD_DECLINE,
    CMD_HISTORY,
    CMD_FIND_MATCH,
    CMD_JOIN_ROOM,
    CMD_LEAVE_ROOM,
    CMD_LIST_PLAYERS,
    CMD_LIST_ROOMS,
    CMD_PLAY_BOT,
    CMD_PROFILE,
    DEFAULT_ELO,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_TURN_TIME_SEC,
    ERR_SERVER_ERROR,
    EVT_CHALLENGE_DECLINED,
    EVT_CHALLENGE_EXPIRED,
    EVT_CHALLENGED,
    EVT_GAME_START,
    EVT_ROOM_JOINED,
    EVT_ROOM_LEFT,
    EVT_STATUS_CHANGE,
    HISTORY_DEFAULT_LIMIT,
    HISTORY_MODE_BOT,
    HISTORY_MODE_PVP,
    RESULT_DRAW,
    RESULT_LOSS,
    RESULT_WIN,
    ROOM_STATUS_WAITING,
    STATUS_IDLE,
    STATUS_IN_GAME,
    STATUS_IN_ROOM,
    STATUS_OFFLINE,
    format_error_message,
    is_valid_password,
    is_valid_turn_time,
)

_STATUS_BADGES: dict[str, tuple[str, str]] = {
    STATUS_IDLE: ("Rảnh", "#10B981"),
    STATUS_IN_ROOM: ("Trong phòng", "#F59E0B"),
    STATUS_IN_GAME: ("Đang đấu", "#3B82F6"),
}


def _format_turn_time(turn_time: int) -> str:
    return "Không giới hạn" if turn_time == 0 else f"{turn_time}s / lượt"


def _center_toplevel(win: ctk.CTkToplevel, parent: ctk.CTkBaseClass, width: int, height: int) -> None:
    try:
        root = parent.winfo_toplevel()
        root.update_idletasks()
        rx = root.winfo_rootx()
        ry = root.winfo_rooty()
        rw = root.winfo_width() or width
        rh = root.winfo_height() or height
        x = max(0, rx + (rw - width) // 2)
        y = max(0, ry + (rh - height) // 2)
        win.geometry(f"{width}x{height}+{x}+{y}")
    except Exception:
        win.geometry(f"{width}x{height}")


class _TurnTimeSelector(ctk.CTkFrame):
    """Reusable turn_time radio selector (presets 0..120s + custom 5..120s)."""

    _PRESETS: list[tuple[str, int]] = [
        ("Không giới hạn (0s)", 0),
        ("15 giây", 15),
        ("30 giây (Mặc định)", 30),
        ("60 giây", 60),
        ("120 giây", 120),
    ]

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        on_change: Callable[[], None] | None = None,
        on_submit: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self._on_change = on_change
        self.grid_columnconfigure(0, weight=1)

        self.preset_var = ctk.StringVar(value=str(DEFAULT_TURN_TIME_SEC))
        for idx, (label, seconds) in enumerate(self._PRESETS):
            rb = ctk.CTkRadioButton(
                self,
                text=label,
                variable=self.preset_var,
                value=str(seconds),
                command=self._on_preset_selected,
            )
            rb.grid(row=idx, column=0, padx=4, pady=3, sticky="w")

        custom_row = ctk.CTkFrame(self, fg_color="transparent")
        custom_row.grid(row=len(self._PRESETS), column=0, padx=4, pady=(6, 0), sticky="ew")
        custom_row.grid_columnconfigure(1, weight=1)

        self.custom_rb = ctk.CTkRadioButton(
            custom_row,
            text="Tùy chỉnh (5–120s):",
            variable=self.preset_var,
            value="custom",
            command=self._on_custom_selected,
        )
        self.custom_rb.grid(row=0, column=0, padx=(0, 8), sticky="w")

        self.custom_entry = ctk.CTkEntry(custom_row, width=90, placeholder_text="45")
        self.custom_entry.grid(row=0, column=1, sticky="w")
        self.custom_entry.configure(state="disabled")
        if on_submit is not None:
            self.custom_entry.bind("<Return>", lambda _e: on_submit())

    def _on_preset_selected(self) -> None:
        self.custom_entry.configure(state="disabled")
        if self._on_change is not None:
            self._on_change()

    def _on_custom_selected(self) -> None:
        self.custom_entry.configure(state="normal")
        self.custom_entry.focus_set()
        if self._on_change is not None:
            self._on_change()

    def get_turn_time(self) -> tuple[int | None, str | None]:
        """Validate selection and return ``(turn_time, error_message)``."""
        choice = self.preset_var.get()
        if choice == "custom":
            raw = self.custom_entry.get().strip()
            try:
                turn_time = int(raw)
            except ValueError:
                return None, "Vui lòng nhập số nguyên hợp lệ (0 hoặc 5–120)."
        else:
            turn_time = int(choice)

        if not is_valid_turn_time(turn_time):
            return None, "Thời gian lượt phải là 0 (không giới hạn) hoặc từ 5 đến 120 giây."
        return turn_time, None


class TurnTimeDialog(ctk.CTkToplevel):
    """Modal dialog for choosing ``turn_time`` (0 or 5..120s)."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        title: str,
        subtitle: str,
        confirm_text: str,
        on_confirm: Callable[[int], None],
        on_close: Callable[[TurnTimeDialog], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.on_confirm = on_confirm
        self._on_close_cb = on_close
        self._closed = False

        self.title(title)
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        _center_toplevel(self, master, 400, 370)
        self.protocol("WM_DELETE_WINDOW", self.close_safely)

        self.grid_columnconfigure(0, weight=1)
        container = ctk.CTkFrame(self, corner_radius=12)
        container.grid(row=0, column=0, padx=18, pady=18, sticky="nsew")
        container.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            container,
            text=title,
            font=ctk.CTkFont(size=18, weight="bold"),
        ).grid(row=0, column=0, padx=18, pady=(16, 4), sticky="w")

        ctk.CTkLabel(
            container,
            text=subtitle,
            font=ctk.CTkFont(size=12),
            text_color=("gray45", "gray70"),
            wraplength=330,
            justify="left",
        ).grid(row=1, column=0, padx=18, pady=(0, 10), sticky="w")

        self.turn_time_selector = _TurnTimeSelector(
            container,
            on_change=lambda: self.error_label.configure(text=""),
            on_submit=self._submit,
        )
        self.turn_time_selector.grid(row=2, column=0, padx=18, pady=(0, 4), sticky="ew")
        self.preset_var = self.turn_time_selector.preset_var
        self.custom_rb = self.turn_time_selector.custom_rb
        self.custom_entry = self.turn_time_selector.custom_entry

        self.error_label = ctk.CTkLabel(
            container,
            text="",
            font=ctk.CTkFont(size=12),
            text_color="#F87171",
            wraplength=330,
            justify="left",
        )
        self.error_label.grid(row=3, column=0, padx=18, pady=(4, 6), sticky="w")

        btn_row = ctk.CTkFrame(container, fg_color="transparent")
        btn_row.grid(row=4, column=0, padx=18, pady=(4, 16), sticky="ew")
        btn_row.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkButton(
            btn_row,
            text="Hủy",
            fg_color="transparent",
            border_width=1,
            command=self.close_safely,
        ).grid(row=0, column=0, padx=(0, 6), sticky="ew")

        ctk.CTkButton(
            btn_row,
            text=confirm_text,
            font=ctk.CTkFont(weight="bold"),
            command=self._submit,
        ).grid(row=0, column=1, padx=(6, 0), sticky="ew")

    def _submit(self) -> None:
        turn_time, err = self.turn_time_selector.get_turn_time()
        if err is not None or turn_time is None:
            self.error_label.configure(text=err or "")
            return

        cb = self.on_confirm
        self.close_safely()
        cb(turn_time)

    def close_safely(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._on_close_cb is not None:
            self._on_close_cb(self)
        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:
            pass


class PlayBotDialog(ctk.CTkToplevel):
    """Modal dialog for choosing Bot AI difficulty (EASY/MEDIUM/HARD) and ``turn_time``."""

    _DIFFICULTY_OPTIONS: list[tuple[str, str]] = [
        (f"Dễ — BOT_EASY (ELO {BOT_EASY_ELO})", BOT_DIFFICULTY_EASY),
        (f"Trung bình — BOT_MEDIUM (ELO {BOT_MEDIUM_ELO})", BOT_DIFFICULTY_MEDIUM),
        (f"Khó — BOT_HARD (ELO {BOT_HARD_ELO})", BOT_DIFFICULTY_HARD),
    ]

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        on_confirm: Callable[[str, int], None],
        on_close: Callable[[PlayBotDialog], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.on_confirm = on_confirm
        self._on_close_cb = on_close
        self._closed = False

        self.title("Đấu với Bot AI")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        _center_toplevel(self, master, 430, 520)
        self.protocol("WM_DELETE_WINDOW", self.close_safely)

        self.grid_columnconfigure(0, weight=1)
        container = ctk.CTkFrame(self, corner_radius=12)
        container.grid(row=0, column=0, padx=18, pady=18, sticky="nsew")
        container.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            container,
            text="Đấu với Bot AI",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).grid(row=0, column=0, padx=18, pady=(16, 4), sticky="w")

        ctk.CTkLabel(
            container,
            text="Đấu với Bot có thể được cộng ELO theo kết quả và chênh lệch ELO; không bị trừ ELO.",
            font=ctk.CTkFont(size=12),
            text_color="#93C5FD",
            wraplength=360,
            justify="left",
        ).grid(row=1, column=0, padx=18, pady=(0, 10), sticky="w")

        ctk.CTkLabel(
            container,
            text="Chọn độ khó Bot:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=2, column=0, padx=18, pady=(0, 4), sticky="w")

        self.difficulty_var = ctk.StringVar(value=BOT_DIFFICULTY_MEDIUM)
        for idx, (label, diff_code) in enumerate(self._DIFFICULTY_OPTIONS, start=3):
            ctk.CTkRadioButton(
                container,
                text=label,
                variable=self.difficulty_var,
                value=diff_code,
                command=lambda: self.error_label.configure(text=""),
            ).grid(row=idx, column=0, padx=22, pady=3, sticky="w")

        ctk.CTkLabel(
            container,
            text="Thời gian mỗi lượt:",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=6, column=0, padx=18, pady=(10, 4), sticky="w")

        self.turn_time_selector = _TurnTimeSelector(
            container,
            on_change=lambda: self.error_label.configure(text=""),
            on_submit=self._submit,
        )
        self.turn_time_selector.grid(row=7, column=0, padx=18, pady=(0, 4), sticky="ew")

        self.error_label = ctk.CTkLabel(
            container,
            text="",
            font=ctk.CTkFont(size=12),
            text_color="#F87171",
            wraplength=360,
            justify="left",
        )
        self.error_label.grid(row=8, column=0, padx=18, pady=(4, 6), sticky="w")

        btn_row = ctk.CTkFrame(container, fg_color="transparent")
        btn_row.grid(row=9, column=0, padx=18, pady=(4, 16), sticky="ew")
        btn_row.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkButton(
            btn_row,
            text="Hủy",
            fg_color="transparent",
            border_width=1,
            command=self.close_safely,
        ).grid(row=0, column=0, padx=(0, 6), sticky="ew")

        self.confirm_btn = ctk.CTkButton(
            btn_row,
            text="Bắt đầu đấu",
            fg_color="#7C3AED",
            hover_color="#6D28D9",
            font=ctk.CTkFont(weight="bold"),
            command=self._submit,
        )
        self.confirm_btn.grid(row=0, column=1, padx=(6, 0), sticky="ew")

    def _submit(self) -> None:
        turn_time, err = self.turn_time_selector.get_turn_time()
        if err is not None or turn_time is None:
            self.error_label.configure(text=err or "")
            return
        difficulty = self.difficulty_var.get()
        if difficulty not in BOT_USERS:
            self.error_label.configure(text="Vui lòng chọn độ khó Bot hợp lệ.")
            return

        cb = self.on_confirm
        self.close_safely()
        cb(difficulty, turn_time)

    def close_safely(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._on_close_cb is not None:
            self._on_close_cb(self)
        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:
            pass


class ProfileDialog(ctk.CTkToplevel):
    """Modal displaying PvP and vs Bot statistics for a player."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        profile: dict[str, Any],
        on_close: Callable[[ProfileDialog], None] | None = None,
    ) -> None:
        super().__init__(master)
        self._on_close_cb = on_close
        self._closed = False

        username = str(profile.get("user", "?"))
        elo = int(profile.get("elo", DEFAULT_ELO))
        wins = int(profile.get("wins", 0))
        losses = int(profile.get("losses", 0))
        draws = int(profile.get("draws", 0))
        bot_wins = int(profile.get("bot_wins", 0))
        bot_losses = int(profile.get("bot_losses", 0))
        bot_draws = int(profile.get("bot_draws", 0))

        pvp_total = wins + losses + draws
        pvp_rate = f"{(wins * 100.0 / pvp_total):.1f}%" if pvp_total > 0 else "—"
        bot_total = bot_wins + bot_losses + bot_draws
        bot_rate = f"{(bot_wins * 100.0 / bot_total):.1f}%" if bot_total > 0 else "—"

        self.title(f"Hồ sơ người chơi — {username}")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        _center_toplevel(self, master, 440, 320)
        self.protocol("WM_DELETE_WINDOW", self.close_safely)

        self.grid_columnconfigure(0, weight=1)
        root_card = ctk.CTkFrame(self, corner_radius=12)
        root_card.grid(row=0, column=0, padx=18, pady=18, sticky="nsew")
        root_card.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkLabel(
            root_card,
            text=username,
            font=ctk.CTkFont(size=22, weight="bold"),
        ).grid(row=0, column=0, padx=18, pady=(16, 4), sticky="w")

        ctk.CTkLabel(
            root_card,
            text=f"ELO: {elo}",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color="#60A5FA",
        ).grid(row=0, column=1, padx=18, pady=(16, 4), sticky="e")

        pvp_card = ctk.CTkFrame(root_card, corner_radius=10)
        pvp_card.grid(row=1, column=0, padx=(18, 8), pady=12, sticky="nsew")
        ctk.CTkLabel(
            pvp_card,
            text="Đấu người (PvP)",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#34D399",
        ).pack(anchor="w", padx=14, pady=(12, 6))
        ctk.CTkLabel(
            pvp_card,
            text=f"Thắng: {wins}\nThua: {losses}\nHòa: {draws}\nTỉ lệ thắng: {pvp_rate}",
            justify="left",
            font=ctk.CTkFont(size=13),
        ).pack(anchor="w", padx=14, pady=(0, 12))

        bot_card = ctk.CTkFrame(root_card, corner_radius=10)
        bot_card.grid(row=1, column=1, padx=(8, 18), pady=12, sticky="nsew")
        ctk.CTkLabel(
            bot_card,
            text="Đấu máy (vs Bot)",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color="#FBBF24",
        ).pack(anchor="w", padx=14, pady=(12, 6))
        ctk.CTkLabel(
            bot_card,
            text=f"Thắng: {bot_wins}\nThua: {bot_losses}\nHòa: {bot_draws}\nTỉ lệ thắng: {bot_rate}",
            justify="left",
            font=ctk.CTkFont(size=13),
        ).pack(anchor="w", padx=14, pady=(0, 12))

        ctk.CTkButton(
            root_card,
            text="Đóng",
            height=36,
            command=self.close_safely,
        ).grid(row=2, column=0, columnspan=2, padx=18, pady=(4, 16), sticky="ew")

    def close_safely(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._on_close_cb is not None:
            self._on_close_cb(self)
        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:
            pass


class ChangePasswordDialog(ctk.CTkToplevel):
    """Modal for changing the current user's password via ``CHANGEPASS``."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        app: Any,
        on_close: Callable[[ChangePasswordDialog], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.app = app
        self._on_close_cb = on_close
        self._closed = False
        self._busy = False

        self.title("Đổi mật khẩu")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        _center_toplevel(self, master, 400, 390)
        self.protocol("WM_DELETE_WINDOW", self.close_safely)

        self.grid_columnconfigure(0, weight=1)
        card = ctk.CTkFrame(self, corner_radius=12)
        card.grid(row=0, column=0, padx=18, pady=18, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Đổi mật khẩu tài khoản",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).grid(row=0, column=0, padx=18, pady=(16, 12), sticky="w")

        ctk.CTkLabel(card, text="Mật khẩu cũ", anchor="w").grid(
            row=1, column=0, padx=18, pady=(0, 4), sticky="ew"
        )
        self.old_entry = ctk.CTkEntry(card, show="*", placeholder_text="Nhập mật khẩu hiện tại")
        self.old_entry.grid(row=2, column=0, padx=18, pady=(0, 10), sticky="ew")

        ctk.CTkLabel(card, text="Mật khẩu mới", anchor="w").grid(
            row=3, column=0, padx=18, pady=(0, 4), sticky="ew"
        )
        self.new_entry = ctk.CTkEntry(card, show="*", placeholder_text="6–32 ký tự, không khoảng trắng")
        self.new_entry.grid(row=4, column=0, padx=18, pady=(0, 10), sticky="ew")

        ctk.CTkLabel(card, text="Xác nhận mật khẩu mới", anchor="w").grid(
            row=5, column=0, padx=18, pady=(0, 4), sticky="ew"
        )
        self.confirm_entry = ctk.CTkEntry(card, show="*", placeholder_text="Nhập lại mật khẩu mới")
        self.confirm_entry.grid(row=6, column=0, padx=18, pady=(0, 8), sticky="ew")
        self.confirm_entry.bind("<Return>", lambda _e: self._submit())

        self.show_var = ctk.BooleanVar(value=False)
        self.show_cb = ctk.CTkCheckBox(
            card,
            text="Hiển thị mật khẩu",
            variable=self.show_var,
            command=self._toggle_show,
            font=ctk.CTkFont(size=12),
        )
        self.show_cb.grid(row=7, column=0, padx=18, pady=(2, 8), sticky="w")

        self.status_label = ctk.CTkLabel(
            card,
            text="",
            font=ctk.CTkFont(size=12),
            text_color="#F87171",
            wraplength=330,
            justify="left",
        )
        self.status_label.grid(row=8, column=0, padx=18, pady=(0, 8), sticky="ew")

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=9, column=0, padx=18, pady=(0, 16), sticky="ew")
        btn_row.grid_columnconfigure((0, 1), weight=1)

        self.cancel_btn = ctk.CTkButton(
            btn_row,
            text="Đóng",
            fg_color="transparent",
            border_width=1,
            command=self.close_safely,
        )
        self.cancel_btn.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        self.submit_btn = ctk.CTkButton(
            btn_row,
            text="Cập nhật",
            font=ctk.CTkFont(weight="bold"),
            command=self._submit,
        )
        self.submit_btn.grid(row=0, column=1, padx=(6, 0), sticky="ew")

    def _toggle_show(self) -> None:
        mask = "" if self.show_var.get() else "*"
        self.old_entry.configure(show=mask)
        self.new_entry.configure(show=mask)
        self.confirm_entry.configure(show=mask)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        for widget in (
            self.old_entry,
            self.new_entry,
            self.confirm_entry,
            self.show_cb,
            self.submit_btn,
        ):
            widget.configure(state=state)

    def _submit(self) -> None:
        if self._busy:
            return
        old_pass = self.old_entry.get()
        new_pass = self.new_entry.get()
        confirm = self.confirm_entry.get()

        if not is_valid_password(old_pass) or not is_valid_password(new_pass):
            self.status_label.configure(
                text="Mật khẩu phải dài 6–32 ký tự và không chứa khoảng trắng.",
                text_color="#F87171",
            )
            return
        if new_pass != confirm:
            self.status_label.configure(
                text="Mật khẩu mới xác nhận không khớp.",
                text_color="#F87171",
            )
            return

        self._set_busy(True)
        self.status_label.configure(text="Đang cập nhật mật khẩu...", text_color="#93C5FD")
        try:
            self.app.client.send_command(
                CMD_CHANGEPASS,
                {"old": old_pass, "new": new_pass},
                on_ok=self._on_ok,
                on_err=self._on_err,
            )
        except (ConnectionError, ValueError) as exc:
            self._set_busy(False)
            self.status_label.configure(text=f"Lỗi gửi yêu cầu: {exc}", text_color="#F87171")

    def _on_ok(self, _msg: dict[str, Any]) -> None:
        if self._closed or not self.winfo_exists():
            return
        self._set_busy(False)
        self.old_entry.delete(0, "end")
        self.new_entry.delete(0, "end")
        self.confirm_entry.delete(0, "end")
        self.status_label.configure(
            text="Đổi mật khẩu thành công!",
            text_color="#34D399",
        )

    def _on_err(self, msg: dict[str, Any]) -> None:
        if self._closed or not self.winfo_exists():
            return
        self._set_busy(False)
        self.status_label.configure(
            text=format_error_message(msg.get("code"), msg.get("reason")),
            text_color="#F87171",
        )

    def close_safely(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._on_close_cb is not None:
            self._on_close_cb(self)
        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:
            pass


class HistoryDialog(ctk.CTkToplevel):
    """Modal listing past games with All / PvP / vs Bot tabs and Replay buttons."""

    TAB_ALL = "Tất cả"
    TAB_PVP = "PvP (Đấu người)"
    TAB_BOT = "vs Bot (Đấu máy)"

    _MODE_BY_TAB: dict[str, str | None] = {
        TAB_ALL: None,
        TAB_PVP: HISTORY_MODE_PVP,
        TAB_BOT: HISTORY_MODE_BOT,
    }
    _RESULT_BADGE: dict[str, tuple[str, str]] = {
        RESULT_WIN: ("Thắng", "#34D399"),
        RESULT_LOSS: ("Thua", "#F87171"),
        RESULT_DRAW: ("Hòa", "#FBBF24"),
    }

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        app: Any,
        *,
        on_watch_replay: Callable[[int], None],
        on_close: Callable[[HistoryDialog], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.app = app
        self._on_watch_replay = on_watch_replay
        self._on_close_cb = on_close
        self._closed = False
        self._current_tab = self.TAB_ALL
        self.games: list[dict[str, Any]] = []

        self.title("Lịch sử đấu")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        _center_toplevel(self, master, 620, 480)
        self.protocol("WM_DELETE_WINDOW", self.close_safely)

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        card = ctk.CTkFrame(self, corner_radius=12)
        card.grid(row=0, column=0, padx=16, pady=16, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(2, weight=1)

        top = ctk.CTkFrame(card, fg_color="transparent")
        top.grid(row=0, column=0, padx=16, pady=(14, 8), sticky="ew")
        top.grid_columnconfigure(0, weight=1)

        self.filter_seg = ctk.CTkSegmentedButton(
            top,
            values=[self.TAB_ALL, self.TAB_PVP, self.TAB_BOT],
            command=self._on_tab_change,
        )
        self.filter_seg.set(self.TAB_ALL)
        self.filter_seg.grid(row=0, column=0, padx=(0, 8), sticky="ew")

        self.refresh_btn = ctk.CTkButton(
            top,
            text="Làm mới",
            width=90,
            height=30,
            command=self.refresh,
        )
        self.refresh_btn.grid(row=0, column=1, sticky="e")

        self.status_label = ctk.CTkLabel(
            card,
            text="",
            font=ctk.CTkFont(size=12),
            text_color="#93C5FD",
            anchor="w",
        )
        self.status_label.grid(row=1, column=0, padx=16, pady=(0, 4), sticky="ew")

        self.scroll = ctk.CTkScrollableFrame(card, corner_radius=8)
        self.scroll.grid(row=2, column=0, padx=16, pady=(0, 12), sticky="nsew")
        self.scroll.grid_columnconfigure(0, weight=1)

        ctk.CTkButton(
            card,
            text="Đóng",
            height=34,
            fg_color="#374151",
            hover_color="#4B5563",
            command=self.close_safely,
        ).grid(row=3, column=0, padx=16, pady=(0, 14), sticky="e")

        self.refresh()

    def _on_tab_change(self, tab: str) -> None:
        self._current_tab = tab
        self.refresh()

    def refresh(self) -> None:
        if self._closed or not self.app.client.connected:
            return
        mode = self._MODE_BY_TAB.get(self._current_tab)
        payload: dict[str, Any] = {"limit": HISTORY_DEFAULT_LIMIT}
        if mode is not None:
            payload["mode"] = mode
        self.status_label.configure(text="Đang tải lịch sử đấu...", text_color="#93C5FD")
        try:
            self.app.client.send_command(
                CMD_HISTORY,
                payload,
                on_ok=self._on_history_ok,
                on_err=self._on_history_err,
            )
        except ConnectionError as exc:
            self.status_label.configure(text=f"Không thể tải lịch sử: {exc}", text_color="#F87171")

    def _on_history_ok(self, msg: dict[str, Any]) -> None:
        if self._closed or not self.winfo_exists():
            return
        self.games = list(msg.get("games", []))
        self.status_label.configure(
            text=f"Hiển thị {len(self.games)} ván gần nhất ({self._current_tab}).",
            text_color="#93C5FD",
        )
        self._render_games()

    def _on_history_err(self, msg: dict[str, Any]) -> None:
        if self._closed or not self.winfo_exists():
            return
        self.status_label.configure(
            text=format_error_message(msg.get("code"), msg.get("reason")),
            text_color="#F87171",
        )

    def _render_games(self) -> None:
        for child in self.scroll.winfo_children():
            child.destroy()

        if not self.games:
            ctk.CTkLabel(
                self.scroll,
                text="Chưa có ván đấu nào trong mục này.",
                text_color=("gray45", "gray65"),
            ).grid(row=0, column=0, pady=28)
            return

        for idx, game in enumerate(self.games):
            game_id = int(game.get("game_id", 0))
            opponent = str(game.get("opponent", "?"))
            result = str(game.get("result", RESULT_DRAW))
            elo_delta = int(game.get("elo_delta", 0))
            ts = game.get("time")

            row = ctk.CTkFrame(self.scroll, corner_radius=8)
            row.grid(row=idx, column=0, pady=4, padx=4, sticky="ew")
            row.grid_columnconfigure(0, weight=1)

            res_text, res_color = self._RESULT_BADGE.get(result, (result, "#93C5FD"))
            delta_str = f"+{elo_delta}" if elo_delta > 0 else str(elo_delta)
            time_str = ""
            if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0:
                time_str = f" · {datetime.fromtimestamp(ts).strftime('%d/%m/%Y %H:%M')}"

            left = ctk.CTkFrame(row, fg_color="transparent")
            left.grid(row=0, column=0, padx=10, pady=8, sticky="w")

            ctk.CTkLabel(
                left,
                text=f"Ván #{game_id} — vs {opponent}",
                font=ctk.CTkFont(size=13, weight="bold"),
            ).pack(anchor="w")
            ctk.CTkLabel(
                left,
                text=f"ELO: {delta_str}{time_str}",
                font=ctk.CTkFont(size=12),
                text_color=("gray45", "gray65"),
            ).pack(anchor="w")

            right = ctk.CTkFrame(row, fg_color="transparent")
            right.grid(row=0, column=1, padx=10, pady=8, sticky="e")

            ctk.CTkLabel(
                right,
                text=res_text,
                font=ctk.CTkFont(size=12, weight="bold"),
                text_color=res_color,
                width=52,
            ).pack(side="left", padx=(0, 8))

            ctk.CTkButton(
                right,
                text="Xem lại",
                width=84,
                height=28,
                command=lambda gid=game_id: self._on_watch_replay(gid),
            ).pack(side="left")

    def close_safely(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._on_close_cb is not None:
            self._on_close_cb(self)
        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:
            pass


class IncomingChallengeDialog(ctk.CTkToplevel):
    """Popup shown when receiving ``EVT_CHALLENGED`` with 30s countdown."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        challenger: str,
        *,
        timeout_sec: int = CHALLENGE_TIMEOUT_SEC,
        on_accept: Callable[[str], None],
        on_decline: Callable[[str], None],
        on_close: Callable[[str], None],
    ) -> None:
        super().__init__(master)
        self.challenger = challenger
        self._remaining = timeout_sec
        self._on_accept = on_accept
        self._on_decline = on_decline
        self._on_close_cb = on_close
        self._closed = False
        self._busy = False
        self._timer_id: str | None = None

        self.title("Lời mời thách đấu")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        _center_toplevel(self, master, 380, 250)
        self.protocol("WM_DELETE_WINDOW", self._on_window_close)

        self.grid_columnconfigure(0, weight=1)
        card = ctk.CTkFrame(self, corner_radius=12)
        card.grid(row=0, column=0, padx=18, pady=18, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Thách đấu mới!",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color="#FBBF24",
        ).grid(row=0, column=0, padx=18, pady=(16, 6))

        ctk.CTkLabel(
            card,
            text=f"Người chơi {challenger} muốn thách đấu với bạn.",
            font=ctk.CTkFont(size=14),
            wraplength=320,
            justify="center",
        ).grid(row=1, column=0, padx=18, pady=(0, 8))

        self.countdown_label = ctk.CTkLabel(
            card,
            text=f"Tự động hết hạn sau {self._remaining}s",
            font=ctk.CTkFont(size=12),
            text_color="#93C5FD",
        )
        self.countdown_label.grid(row=2, column=0, padx=18, pady=(0, 8))

        self.status_label = ctk.CTkLabel(
            card,
            text="",
            wraplength=320,
            justify="center",
            font=ctk.CTkFont(size=12),
            text_color="#F87171",
        )
        self.status_label.grid(row=3, column=0, padx=18, pady=(0, 10))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=4, column=0, padx=18, pady=(0, 16), sticky="ew")
        btn_row.grid_columnconfigure((0, 1), weight=1)

        self.decline_btn = ctk.CTkButton(
            btn_row,
            text="Từ chối",
            fg_color="#DC2626",
            hover_color="#B91C1C",
            command=self._handle_decline,
        )
        self.decline_btn.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        self.accept_btn = ctk.CTkButton(
            btn_row,
            text="Chấp nhận",
            fg_color="#059669",
            hover_color="#047857",
            font=ctk.CTkFont(weight="bold"),
            command=self._handle_accept,
        )
        self.accept_btn.grid(row=0, column=1, padx=(6, 0), sticky="ew")

        self._timer_id = self.after(1000, self._tick)

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if self._closed or not self.winfo_exists():
            return
        state = "disabled" if busy else "normal"
        self.accept_btn.configure(state=state)
        self.decline_btn.configure(state=state)

    def show_error(self, message: str) -> None:
        if self._closed or not self.winfo_exists():
            return
        self.status_label.configure(text=message)

    def _on_window_close(self) -> None:
        if self._busy:
            return
        self._handle_decline()

    def _tick(self) -> None:
        self._timer_id = None
        if self._closed or not self.winfo_exists():
            return
        self._remaining -= 1
        if self._remaining <= 0:
            self.close_safely()
            return
        self.countdown_label.configure(text=f"Tự động hết hạn sau {self._remaining}s")
        self._timer_id = self.after(1000, self._tick)

    def _handle_accept(self) -> None:
        if self._busy or self._closed:
            return
        self.set_busy(True)
        self.show_error("")
        self._on_accept(self.challenger)

    def _handle_decline(self) -> None:
        if self._busy or self._closed:
            return
        self.set_busy(True)
        self.show_error("")
        self._on_decline(self.challenger)

    def close_safely(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._timer_id is not None:
            try:
                self.after_cancel(self._timer_id)
            except Exception:
                pass
            self._timer_id = None
        self._on_close_cb(self.challenger)
        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:
            pass


class LobbyFrame(ctk.CTkFrame):
    """Full Week 2 lobby UI: realtime players, waiting rooms, challenges, profile, password."""

    def __init__(self, master: ctk.CTkBaseClass, app: Any) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app

        self.username: str = ""
        self.elo: int = DEFAULT_ELO
        self.host: str = DEFAULT_HOST
        self.port: int = DEFAULT_PORT

        self._local_status: str = STATUS_IDLE
        self._match_search_state = "idle"
        self._match_search_generation = 0
        self._current_room_id: int | None = None
        self._current_room_turn_time: int = DEFAULT_TURN_TIME_SEC
        self._outgoing_target: str | None = None
        self._outgoing_remaining: int = 0
        self._outgoing_after_id: str | None = None
        self._notice_after_id: str | None = None

        self.players_data: dict[str, dict[str, Any]] = {}
        self.rooms_data: list[dict[str, Any]] = []

        self._incoming_dialogs: dict[str, IncomingChallengeDialog] = {}
        self._active_modals: set[Any] = set()

        self._build_ui()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # 1. Header bar
        header = ctk.CTkFrame(self, corner_radius=12)
        header.grid(row=0, column=0, padx=18, pady=(16, 8), sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        info_box = ctk.CTkFrame(header, fg_color="transparent")
        info_box.grid(row=0, column=0, padx=16, pady=12, sticky="w")

        self.user_title_label = ctk.CTkLabel(
            info_box,
            text="Connect Four Online",
            font=ctk.CTkFont(size=20, weight="bold"),
        )
        self.user_title_label.pack(anchor="w")

        self.session_meta_label = ctk.CTkLabel(
            info_box,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=("gray45", "gray70"),
        )
        self.session_meta_label.pack(anchor="w", pady=(2, 0))

        header_btns = ctk.CTkFrame(header, fg_color="transparent")
        header_btns.grid(row=0, column=1, padx=16, pady=12, sticky="e")

        self.play_bot_btn = ctk.CTkButton(
            header_btns,
            text="Đấu với Bot",
            width=112,
            height=34,
            fg_color="#7C3AED",
            hover_color="#6D28D9",
            command=self._open_play_bot_dialog,
        )
        self.play_bot_btn.pack(side="left", padx=(0, 8))

        self.find_match_btn = ctk.CTkButton(header_btns, text="Tìm trận ELO", width=112, height=34, command=self._send_find_match)
        self.find_match_btn.pack(side="left", padx=(0, 8))

        self.profile_btn = ctk.CTkButton(
            header_btns,
            text="Hồ sơ",
            width=90,
            height=34,
            command=lambda: self._open_profile(),
        )
        self.profile_btn.pack(side="left", padx=(0, 8))

        self.history_btn = ctk.CTkButton(
            header_btns,
            text="Lịch sử",
            width=90,
            height=34,
            fg_color="#059669",
            hover_color="#047857",
            command=self._open_history,
        )
        self.history_btn.pack(side="left", padx=(0, 8))

        self.changepass_btn = ctk.CTkButton(
            header_btns,
            text="Đổi mật khẩu",
            width=120,
            height=34,
            fg_color="#374151",
            hover_color="#4B5563",
            command=self._open_change_password,
        )
        self.changepass_btn.pack(side="left", padx=(0, 8))

        self.logout_btn = ctk.CTkButton(
            header_btns,
            text="Đăng xuất",
            width=104,
            height=34,
            fg_color="#DC2626",
            hover_color="#B91C1C",
            command=self.app.logout,
        )
        self.logout_btn.pack(side="left")

        # 2. Inline notification bar
        self.notice_label = ctk.CTkLabel(
            self,
            text="",
            font=ctk.CTkFont(size=12),
            anchor="w",
            text_color="#93C5FD",
        )
        self.notice_label.grid(row=1, column=0, padx=22, pady=(0, 4), sticky="ew")

        # 3. Dynamic state banners (Room banner + Outgoing challenge banner)
        self.banner_container = ctk.CTkFrame(self, fg_color="transparent")
        self.banner_container.grid(row=2, column=0, padx=18, pady=(0, 6), sticky="ew")
        self.banner_container.grid_columnconfigure(0, weight=1)

        self.room_banner = ctk.CTkFrame(
            self.banner_container,
            corner_radius=10,
            fg_color="#1E3A8A",
        )
        self.room_banner.grid_columnconfigure(0, weight=1)
        self.room_banner_label = ctk.CTkLabel(
            self.room_banner,
            text="",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#DBEAFE",
        )
        self.room_banner_label.grid(row=0, column=0, padx=14, pady=10, sticky="w")
        self.leave_room_btn = ctk.CTkButton(
            self.room_banner,
            text="Rời phòng",
            width=110,
            height=30,
            fg_color="#DC2626",
            hover_color="#B91C1C",
            command=self._send_leave_room,
        )
        self.leave_room_btn.grid(row=0, column=1, padx=14, pady=8, sticky="e")

        self.challenge_banner = ctk.CTkFrame(
            self.banner_container,
            corner_radius=10,
            fg_color="#78350F",
        )
        self.challenge_banner.grid_columnconfigure(0, weight=1)
        self.challenge_banner_label = ctk.CTkLabel(
            self.challenge_banner,
            text="",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color="#FEF3C7",
        )
        self.challenge_banner_label.grid(row=0, column=0, padx=14, pady=10, sticky="w")

        self.match_search_banner = ctk.CTkFrame(self.banner_container, corner_radius=10, fg_color="#064E3B")
        self.match_search_banner.grid_columnconfigure(0, weight=1)
        self.match_search_label = ctk.CTkLabel(self.match_search_banner, text="Đang tìm đối thủ theo ELO…")
        self.match_search_label.grid(row=0, column=0, padx=14, pady=10, sticky="w")
        self.cancel_match_btn = ctk.CTkButton(self.match_search_banner, text="Hủy tìm", width=100, command=self._send_cancel_match)
        self.cancel_match_btn.grid(row=0, column=1, padx=14, pady=8, sticky="e")

        # 4. Main 2-column area
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=3, column=0, padx=18, pady=(2, 16), sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        # Left column: Online players
        players_card = ctk.CTkFrame(body, corner_radius=12)
        players_card.grid(row=0, column=0, padx=(0, 8), sticky="nsew")
        players_card.grid_columnconfigure(0, weight=1)
        players_card.grid_rowconfigure(1, weight=1)

        p_head = ctk.CTkFrame(players_card, fg_color="transparent")
        p_head.grid(row=0, column=0, padx=14, pady=(12, 8), sticky="ew")
        p_head.grid_columnconfigure(0, weight=1)

        self.players_header_label = ctk.CTkLabel(
            p_head,
            text="Người chơi Online (0)",
            font=ctk.CTkFont(size=15, weight="bold"),
        )
        self.players_header_label.grid(row=0, column=0, sticky="w")

        self.refresh_players_btn = ctk.CTkButton(
            p_head,
            text="Làm mới",
            width=90,
            height=30,
            command=self.refresh_players,
        )
        self.refresh_players_btn.grid(row=0, column=1, sticky="e")

        self.players_scroll = ctk.CTkScrollableFrame(players_card, corner_radius=8)
        self.players_scroll.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")
        self.players_scroll.grid_columnconfigure(0, weight=1)

        # Right column: Waiting rooms
        rooms_card = ctk.CTkFrame(body, corner_radius=12)
        rooms_card.grid(row=0, column=1, padx=(8, 0), sticky="nsew")
        rooms_card.grid_columnconfigure(0, weight=1)
        rooms_card.grid_rowconfigure(1, weight=1)

        r_head = ctk.CTkFrame(rooms_card, fg_color="transparent")
        r_head.grid(row=0, column=0, padx=14, pady=(12, 8), sticky="ew")
        r_head.grid_columnconfigure(0, weight=1)

        self.rooms_header_label = ctk.CTkLabel(
            r_head,
            text="Phòng Chờ (0)",
            font=ctk.CTkFont(size=15, weight="bold"),
        )
        self.rooms_header_label.grid(row=0, column=0, sticky="w")

        r_btns = ctk.CTkFrame(r_head, fg_color="transparent")
        r_btns.grid(row=0, column=1, sticky="e")

        self.create_room_btn = ctk.CTkButton(
            r_btns,
            text="Tạo phòng",
            width=96,
            height=30,
            fg_color="#059669",
            hover_color="#047857",
            command=self._open_create_room_dialog,
        )
        self.create_room_btn.pack(side="left", padx=(0, 6))

        self.refresh_rooms_btn = ctk.CTkButton(
            r_btns,
            text="Làm mới",
            width=84,
            height=30,
            command=self.refresh_rooms,
        )
        self.refresh_rooms_btn.pack(side="left")

        self.rooms_scroll = ctk.CTkScrollableFrame(rooms_card, corner_radius=8)
        self.rooms_scroll.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")
        self.rooms_scroll.grid_columnconfigure(0, weight=1)

    # ------------------------------------------------------------------
    # Session & Cleanup Lifecycle
    # ------------------------------------------------------------------

    def set_session(self, username: str, elo: int, host: str, port: int) -> None:
        """Reset lobby state for a newly authenticated session and fetch lists."""
        self.cleanup()
        self.username = username
        self.elo = elo
        self.host = host
        self.port = port
        self._local_status = STATUS_IDLE
        self._reset_match_search()
        self._current_room_id = None
        self._outgoing_target = None
        self._outgoing_remaining = 0
        self.players_data = {
            username: {"user": username, "elo": elo, "status": STATUS_IDLE}
        }
        self.rooms_data = []

        self._update_header()
        self._update_banners()
        self._render_players()
        self._render_rooms()
        self.show_notice("Đã vào sảnh chờ.", color="#34D399")

        if self.app.client.connected:
            self.refresh_players()
            self.refresh_rooms()

    def cleanup(self) -> None:
        """Cancel all pending UI timers and close all open modal dialogs."""
        self._reset_match_search()
        if self._outgoing_after_id is not None:
            try:
                self.after_cancel(self._outgoing_after_id)
            except Exception:
                pass
            self._outgoing_after_id = None

        if self._notice_after_id is not None:
            try:
                self.after_cancel(self._notice_after_id)
            except Exception:
                pass
            self._notice_after_id = None

        for dlg in list(self._incoming_dialogs.values()):
            dlg.close_safely()
        self._incoming_dialogs.clear()

        for modal in list(self._active_modals):
            close_fn = getattr(modal, "close_safely", None)
            if callable(close_fn):
                close_fn()
        self._active_modals.clear()

    def _register_modal(self, modal: Any) -> None:
        self._active_modals.add(modal)

    def _unregister_modal(self, modal: Any) -> None:
        self._active_modals.discard(modal)

    # ------------------------------------------------------------------
    # Header, Banners & Notice Helpers
    # ------------------------------------------------------------------

    def _update_header(self) -> None:
        status_text, _ = _STATUS_BADGES.get(self._local_status, (self._local_status, "#9CA3AF"))
        self.user_title_label.configure(text=f"{self.username}   •   ELO {self.elo}")
        self.session_meta_label.configure(
            text=f"Trạng thái: {status_text}   |   Máy chủ: {self.host}:{self.port}"
        )

    def _update_banners(self) -> None:
        if self._match_search_state != "idle":
            self.match_search_label.configure(text="Đang hủy tìm trận…" if self._match_search_state == "cancelling" else "Đang tìm đối thủ theo ELO…")
            self.cancel_match_btn.configure(state="normal" if self._match_search_state == "searching" else "disabled")
            self.match_search_banner.grid(row=2, column=0, pady=(0, 6), sticky="ew")
        else:
            self.match_search_banner.grid_forget()
        if self._current_room_id is not None:
            self.room_banner_label.configure(
                text=(
                    f"Đang chờ đối thủ trong phòng #{self._current_room_id} "
                    f"({_format_turn_time(self._current_room_turn_time)})"
                )
            )
            self.room_banner.grid(row=0, column=0, pady=(0, 6), sticky="ew")
        else:
            self.room_banner.grid_forget()

        if self._outgoing_target is not None:
            self.challenge_banner_label.configure(
                text=(
                    f"Đang chờ {self._outgoing_target} phản hồi lời thách đấu... "
                    f"(còn {self._outgoing_remaining}s)"
                )
            )
            self.challenge_banner.grid(row=1, column=0, pady=(0, 6), sticky="ew")
        else:
            self.challenge_banner.grid_forget()

        can_create = self._can_start_lobby_action()
        self.create_room_btn.configure(state="normal" if can_create else "disabled")
        self.play_bot_btn.configure(state="normal" if can_create else "disabled")
        self.find_match_btn.configure(state="normal" if can_create and self._outgoing_target is None else "disabled")

    def _can_start_lobby_action(self) -> bool:
        return self._local_status == STATUS_IDLE and self._match_search_state == "idle"

    def _reset_match_search(self) -> None:
        self._match_search_generation += 1
        self._match_search_state = "idle"

    def _render_match_search(self) -> None:
        self._update_banners()
        self._render_players()
        self._render_rooms()

    def _send_find_match(self) -> None:
        if not self.app.client.connected or not self._can_start_lobby_action() or self._outgoing_target is not None:
            return
        self._match_search_generation += 1
        generation = self._match_search_generation
        self._match_search_state = "starting"
        self._render_match_search()
        try:
            self.app.client.send_command(CMD_FIND_MATCH, on_ok=lambda _m: self._on_find_match_ok(generation), on_err=lambda m: self._on_match_search_err(generation, m))
        except ConnectionError as exc:
            self._on_match_search_err(generation, {"reason": str(exc)})

    def _on_find_match_ok(self, generation: int) -> None:
        if generation != self._match_search_generation or self._match_search_state != "starting":
            return
        self._match_search_state = "searching"
        for dialog in list(self._incoming_dialogs.values()):
            dialog.close_safely()
        self._set_outgoing_challenge(None)
        self._render_match_search()

    def _on_match_search_err(self, generation: int, msg: dict[str, Any]) -> None:
        if generation != self._match_search_generation:
            return
        if self._match_search_state == "cancelling":
            self._match_search_state = "searching"
        else:
            self._match_search_state = "idle"
        self._render_match_search()
        self.show_notice(format_error_message(msg.get("code"), msg.get("reason")), color="#F87171")

    def _send_cancel_match(self) -> None:
        if self._match_search_state != "searching" or not self.app.client.connected:
            return
        self._match_search_state = "cancelling"
        generation = self._match_search_generation
        self._render_match_search()
        try:
            self.app.client.send_command(CMD_CANCEL_MATCH, on_ok=lambda _m: self._on_cancel_match_ok(generation), on_err=lambda m: self._on_match_search_err(generation, m))
        except ConnectionError as exc:
            self._on_match_search_err(generation, {"reason": str(exc)})

    def _on_cancel_match_ok(self, generation: int) -> None:
        if generation != self._match_search_generation or self._match_search_state != "cancelling":
            return
        self._reset_match_search()
        self._render_match_search()

    def show_notice(self, message: str, *, color: str = "#93C5FD", duration_ms: int = 5000) -> None:
        if self._notice_after_id is not None:
            try:
                self.after_cancel(self._notice_after_id)
            except Exception:
                pass
            self._notice_after_id = None
        self.notice_label.configure(text=message, text_color=color)
        if message and duration_ms > 0:
            self._notice_after_id = self.after(duration_ms, self._clear_notice)

    def _clear_notice(self) -> None:
        self._notice_after_id = None
        if self.winfo_exists():
            self.notice_label.configure(text="")

    def _set_outgoing_challenge(self, target: str | None) -> None:
        if self._outgoing_after_id is not None:
            try:
                self.after_cancel(self._outgoing_after_id)
            except Exception:
                pass
            self._outgoing_after_id = None

        self._outgoing_target = target
        self._outgoing_remaining = CHALLENGE_TIMEOUT_SEC if target else 0
        self._update_banners()
        self._render_players()
        if target is not None:
            self._outgoing_after_id = self.after(1000, self._tick_outgoing_challenge)

    def _tick_outgoing_challenge(self) -> None:
        self._outgoing_after_id = None
        if self._outgoing_target is None or not self.winfo_exists():
            return
        self._outgoing_remaining = max(0, self._outgoing_remaining - 1)
        self._update_banners()
        if self._outgoing_remaining > 0:
            self._outgoing_after_id = self.after(1000, self._tick_outgoing_challenge)

    # ------------------------------------------------------------------
    # Rendering Lists
    # ------------------------------------------------------------------

    def _render_players(self) -> None:
        for child in self.players_scroll.winfo_children():
            child.destroy()

        priority = {STATUS_IDLE: 0, STATUS_IN_ROOM: 1, STATUS_IN_GAME: 2}
        sorted_players = sorted(
            self.players_data.values(),
            key=lambda p: (
                0 if p.get("user") == self.username else 1,
                priority.get(str(p.get("status", "")), 9),
                str(p.get("user", "")),
            ),
        )
        self.players_header_label.configure(text=f"Người chơi Online ({len(sorted_players)})")

        if not sorted_players:
            ctk.CTkLabel(
                self.players_scroll,
                text="Chưa có người chơi nào trực tuyến.",
                text_color=("gray45", "gray65"),
            ).grid(row=0, column=0, pady=24)
            return

        can_challenge_anyone = (
            self._can_start_lobby_action() and self._outgoing_target is None
        )

        for idx, p in enumerate(sorted_players):
            uname = str(p.get("user", ""))
            elo = int(p.get("elo", DEFAULT_ELO))
            status = str(p.get("status", STATUS_IDLE))
            status_label, status_color = _STATUS_BADGES.get(status, (status, "#9CA3AF"))
            is_self = uname == self.username

            row = ctk.CTkFrame(self.players_scroll, corner_radius=8)
            row.grid(row=idx, column=0, pady=4, padx=4, sticky="ew")
            row.grid_columnconfigure(0, weight=1)

            display_name = f"{uname} (Bạn)" if is_self else uname
            left = ctk.CTkFrame(row, fg_color="transparent")
            left.grid(row=0, column=0, padx=10, pady=8, sticky="w")

            ctk.CTkLabel(
                left,
                text=display_name,
                font=ctk.CTkFont(size=13, weight="bold"),
            ).pack(anchor="w")
            ctk.CTkLabel(
                left,
                text=f"ELO {elo}  •  {status_label}",
                font=ctk.CTkFont(size=11),
                text_color=status_color,
            ).pack(anchor="w")

            actions = ctk.CTkFrame(row, fg_color="transparent")
            actions.grid(row=0, column=1, padx=10, pady=8, sticky="e")

            ctk.CTkButton(
                actions,
                text="Hồ sơ",
                width=64,
                height=28,
                fg_color="#374151",
                hover_color="#4B5563",
                command=lambda u=uname: self._open_profile(u),
            ).pack(side="left", padx=(0, 6))

            if not is_self:
                can_challenge = can_challenge_anyone and status == STATUS_IDLE
                ctk.CTkButton(
                    actions,
                    text="Thách đấu",
                    width=88,
                    height=28,
                    state="normal" if can_challenge else "disabled",
                    command=lambda u=uname: self._open_challenge_dialog(u),
                ).pack(side="left")

    def _render_rooms(self) -> None:
        for child in self.rooms_scroll.winfo_children():
            child.destroy()

        self.rooms_header_label.configure(text=f"Phòng Chờ ({len(self.rooms_data)})")

        if not self.rooms_data:
            ctk.CTkLabel(
                self.rooms_scroll,
                text="Chưa có phòng nào. Nhấn 'Tạo phòng' để mở phòng mới.",
                text_color=("gray45", "gray65"),
            ).grid(row=0, column=0, pady=24)
            return

        for idx, room in enumerate(self.rooms_data):
            room_id = int(room.get("room_id", 0))
            host = str(room.get("host", "?"))
            players = int(room.get("players", 1))
            status = str(room.get("status", ROOM_STATUS_WAITING))
            turn_time = int(room.get("turn_time", DEFAULT_TURN_TIME_SEC))

            row = ctk.CTkFrame(self.rooms_scroll, corner_radius=8)
            row.grid(row=idx, column=0, pady=4, padx=4, sticky="ew")
            row.grid_columnconfigure(0, weight=1)

            status_vi = "Đang chờ" if status == ROOM_STATUS_WAITING else "Đang đấu"
            status_color = "#10B981" if status == ROOM_STATUS_WAITING else "#3B82F6"

            left = ctk.CTkFrame(row, fg_color="transparent")
            left.grid(row=0, column=0, padx=10, pady=8, sticky="w")

            ctk.CTkLabel(
                left,
                text=f"Phòng #{room_id} — Chủ phòng: {host}",
                font=ctk.CTkFont(size=13, weight="bold"),
            ).pack(anchor="w")
            ctk.CTkLabel(
                left,
                text=f"{players}/2 người  •  {_format_turn_time(turn_time)}  •  {status_vi}",
                font=ctk.CTkFont(size=11),
                text_color=status_color,
            ).pack(anchor="w")

            can_join = (
                self._can_start_lobby_action()
                and status == ROOM_STATUS_WAITING
                and players < 2
                and host != self.username
            )
            ctk.CTkButton(
                row,
                text="Vào phòng",
                width=92,
                height=28,
                state="normal" if can_join else "disabled",
                command=lambda rid=room_id: self._send_join_room(rid),
            ).grid(row=0, column=1, padx=10, pady=8, sticky="e")

    # ------------------------------------------------------------------
    # Client Commands
    # ------------------------------------------------------------------

    def refresh_players(self) -> None:
        if not self.app.client.connected or self._local_status not in (STATUS_IDLE, STATUS_IN_ROOM):
            return
        try:
            self.app.client.send_command(
                CMD_LIST_PLAYERS,
                on_ok=self._on_list_players_ok,
                on_err=self._on_command_err,
            )
        except ConnectionError as exc:
            self.show_notice(f"Lỗi làm mới người chơi: {exc}", color="#F87171")

    def _on_list_players_ok(self, msg: dict[str, Any]) -> None:
        raw_players = msg.get("players", [])
        updated: dict[str, dict[str, Any]] = {}
        for item in raw_players:
            uname = item.get("user")
            if not isinstance(uname, str) or not uname:
                continue
            updated[uname] = dict(item)
            if uname == self.username:
                self.elo = int(item.get("elo", self.elo))
                self._local_status = str(item.get("status", self._local_status))
        self.players_data = updated
        self._update_header()
        self._render_players()

    def refresh_rooms(self) -> None:
        if not self.app.client.connected or self._local_status not in (STATUS_IDLE, STATUS_IN_ROOM):
            return
        try:
            self.app.client.send_command(
                CMD_LIST_ROOMS,
                on_ok=self._on_list_rooms_ok,
                on_err=self._on_command_err,
            )
        except ConnectionError as exc:
            self.show_notice(f"Lỗi làm mới phòng: {exc}", color="#F87171")

    def _on_list_rooms_ok(self, msg: dict[str, Any]) -> None:
        self.rooms_data = list(msg.get("rooms", []))
        self._render_rooms()

    def _open_profile(self, target_user: str | None = None) -> None:
        if not self.app.client.connected:
            return
        payload = {"user": target_user} if target_user else None
        try:
            self.app.client.send_command(
                CMD_PROFILE,
                payload,
                on_ok=self._on_profile_ok,
                on_err=self._on_command_err,
            )
        except ConnectionError as exc:
            self.show_notice(f"Không thể tải hồ sơ: {exc}", color="#F87171")

    def _on_profile_ok(self, msg: dict[str, Any]) -> None:
        if not self.winfo_exists():
            return
        dlg = ProfileDialog(self, msg, on_close=self._unregister_modal)
        self._register_modal(dlg)

    def _open_change_password(self) -> None:
        dlg = ChangePasswordDialog(self, self.app, on_close=self._unregister_modal)
        self._register_modal(dlg)

    def _open_history(self) -> None:
        if not self.app.client.connected:
            return
        dlg = HistoryDialog(
            self,
            self.app,
            on_watch_replay=self._watch_replay_from_history,
            on_close=self._unregister_modal,
        )
        self._register_modal(dlg)

    def _watch_replay_from_history(self, game_id: int) -> None:
        if hasattr(self.app, "open_replay"):
            self.app.open_replay(
                game_id,
                return_to="lobby",
                on_err=lambda m: self.show_notice(
                    format_error_message(m.get("code"), m.get("reason")), color="#F87171"
                ),
            )

    def _open_play_bot_dialog(self) -> None:
        if not self._can_start_lobby_action():
            return
        dlg = PlayBotDialog(
            self,
            on_confirm=self._send_play_bot,
            on_close=self._unregister_modal,
        )
        self._register_modal(dlg)

    def _send_play_bot(self, difficulty: str, turn_time: int) -> None:
        if not self.app.client.connected or not self._can_start_lobby_action():
            return
        try:
            self.app.client.send_command(
                CMD_PLAY_BOT,
                {"difficulty": difficulty, "turn_time": turn_time},
                on_ok=lambda _m: self._on_play_bot_ok(difficulty),
                on_err=self._on_command_err,
            )
        except ConnectionError as exc:
            self.show_notice(f"Lỗi bắt đầu đấu với Bot: {exc}", color="#F87171")

    def _on_play_bot_ok(self, difficulty: str) -> None:
        bot_name = BOT_USERS.get(difficulty, difficulty)
        self.show_notice(f"Đang bắt đầu ván đấu với {bot_name}...", color="#34D399")

    def _open_create_room_dialog(self) -> None:
        if not self._can_start_lobby_action():
            return
        dlg = TurnTimeDialog(
            self,
            title="Tạo phòng mới",
            subtitle="Chọn thời gian tối đa cho mỗi lượt đi:",
            confirm_text="Tạo phòng",
            on_confirm=self._send_create_room,
            on_close=self._unregister_modal,
        )
        self._register_modal(dlg)

    def _send_create_room(self, turn_time: int) -> None:
        if not self.app.client.connected or not self._can_start_lobby_action():
            return
        try:
            self.app.client.send_command(
                CMD_CREATE_ROOM,
                {"turn_time": turn_time},
                on_ok=self._on_create_room_ok,
                on_err=self._on_command_err,
            )
        except ConnectionError as exc:
            self.show_notice(f"Lỗi tạo phòng: {exc}", color="#F87171")

    def _on_create_room_ok(self, msg: dict[str, Any]) -> None:
        self._current_room_id = int(msg.get("room_id", 0))
        self._current_room_turn_time = int(msg.get("turn_time", DEFAULT_TURN_TIME_SEC))
        self._local_status = STATUS_IN_ROOM
        self._set_outgoing_challenge(None)
        if self.username in self.players_data:
            self.players_data[self.username]["status"] = STATUS_IN_ROOM
        self._update_header()
        self._update_banners()
        self._render_players()
        self._render_rooms()
        self.refresh_rooms()
        self.show_notice(
            f"Đã tạo phòng #{self._current_room_id}. Đang chờ người chơi khác tham gia...",
            color="#34D399",
        )

    def _send_join_room(self, room_id: int) -> None:
        if not self.app.client.connected or not self._can_start_lobby_action():
            return
        try:
            self.app.client.send_command(
                CMD_JOIN_ROOM,
                {"room_id": room_id},
                on_ok=self._on_join_room_ok,
                on_err=self._on_command_err,
            )
        except ConnectionError as exc:
            self.show_notice(f"Lỗi vào phòng: {exc}", color="#F87171")

    def _on_join_room_ok(self, msg: dict[str, Any]) -> None:
        room_id = msg.get("room_id")
        self._set_outgoing_challenge(None)
        self.show_notice(f"Đã vào phòng #{room_id}, chuẩn bị bắt đầu ván đấu...", color="#34D399")

    def _send_leave_room(self) -> None:
        if not self.app.client.connected:
            return
        try:
            self.app.client.send_command(
                CMD_LEAVE_ROOM,
                on_ok=self._on_leave_room_ok,
                on_err=self._on_command_err,
            )
        except ConnectionError as exc:
            self.show_notice(f"Lỗi rời phòng: {exc}", color="#F87171")

    def _on_leave_room_ok(self, _msg: dict[str, Any]) -> None:
        self._current_room_id = None
        self._local_status = STATUS_IDLE
        if self.username in self.players_data:
            self.players_data[self.username]["status"] = STATUS_IDLE
        self._update_header()
        self._update_banners()
        self._render_players()
        self._render_rooms()
        self.refresh_rooms()
        self.show_notice("Đã rời phòng chờ.", color="#93C5FD")

    def _open_challenge_dialog(self, target_user: str) -> None:
        if not self._can_start_lobby_action() or self._outgoing_target is not None:
            return
        dlg = TurnTimeDialog(
            self,
            title=f"Thách đấu {target_user}",
            subtitle=f"Chọn thời gian cho mỗi lượt khi đấu với {target_user}:",
            confirm_text="Gửi thách đấu",
            on_confirm=lambda tt: self._send_challenge(target_user, tt),
            on_close=self._unregister_modal,
        )
        self._register_modal(dlg)

    def _send_challenge(self, target_user: str, turn_time: int) -> None:
        if not self.app.client.connected or not self._can_start_lobby_action():
            return
        try:
            self.app.client.send_command(
                CMD_CHALLENGE,
                {"user": target_user, "turn_time": turn_time},
                on_ok=lambda _m: self._on_challenge_ok(target_user),
                on_err=self._on_command_err,
            )
        except ConnectionError as exc:
            self.show_notice(f"Lỗi gửi thách đấu: {exc}", color="#F87171")

    def _on_challenge_ok(self, target_user: str) -> None:
        self._set_outgoing_challenge(target_user)
        self.show_notice(f"Đã gửi lời thách đấu tới {target_user}.", color="#93C5FD")

    def _close_incoming_dialog(self, challenger: str) -> None:
        dlg = self._incoming_dialogs.get(challenger)
        if dlg is not None:
            dlg.close_safely()

    def _on_challenge_reply_err(self, challenger: str, msg: dict[str, Any]) -> None:
        dlg = self._incoming_dialogs.get(challenger)
        if (
            msg.get("code") == ERR_SERVER_ERROR
            and dlg is not None
            and not dlg._closed
            and dlg.winfo_exists()
        ):
            err_text = format_error_message(msg.get("code"), msg.get("reason"))
            dlg.set_busy(False)
            dlg.show_error(err_text)
            self.show_notice(err_text, color="#F87171")
            return
        self._close_incoming_dialog(challenger)
        self._on_command_err(msg)

    def _send_accept_challenge(self, challenger: str) -> None:
        # The lobby may still show IN_GAME while the finished board/replay is open.
        # Receiving CHALLENGED proves the server has already returned us to IDLE.
        if not self.app.client.connected or self._match_search_state != "idle":
            self._close_incoming_dialog(challenger)
            return
        try:
            self.app.client.send_command(
                CMD_ACCEPT,
                {"user": challenger},
                on_ok=lambda _m: self._on_accept_challenge_ok(challenger),
                on_err=lambda m: self._on_challenge_reply_err(challenger, m),
            )
        except ConnectionError as exc:
            self._close_incoming_dialog(challenger)
            self.show_notice(f"Lỗi chấp nhận thách đấu: {exc}", color="#F87171")

    def _on_accept_challenge_ok(self, challenger: str) -> None:
        self._close_incoming_dialog(challenger)
        self.show_notice(
            f"Đã chấp nhận thách đấu từ {challenger}. Đang vào trận...", color="#34D399"
        )

    def _send_decline_challenge(self, challenger: str) -> None:
        if not self.app.client.connected:
            self._close_incoming_dialog(challenger)
            return
        try:
            self.app.client.send_command(
                CMD_DECLINE,
                {"user": challenger},
                on_ok=lambda _m: self._on_decline_challenge_ok(challenger),
                on_err=lambda m: self._on_challenge_reply_err(challenger, m),
            )
        except ConnectionError as exc:
            self._close_incoming_dialog(challenger)
            self.show_notice(f"Lỗi từ chối thách đấu: {exc}", color="#F87171")

    def _on_decline_challenge_ok(self, challenger: str) -> None:
        self._close_incoming_dialog(challenger)
        self.show_notice(
            f"Đã từ chối lời thách đấu của {challenger}.", color="#93C5FD"
        )

    def _on_command_err(self, msg: dict[str, Any]) -> None:
        text = format_error_message(msg.get("code"), msg.get("reason"))
        self.show_notice(text, color="#F87171")
        self.refresh_players()
        self.refresh_rooms()

    # ------------------------------------------------------------------
    # Server Push Events
    # ------------------------------------------------------------------

    def on_server_event(self, msg: dict[str, Any]) -> None:
        """Handle real-time server push events routed from ConnectFourApp."""
        evt = msg.get("type")
        if evt == EVT_STATUS_CHANGE:
            self._handle_status_change(msg)
        elif evt == EVT_ROOM_JOINED:
            guest = msg.get("user", "?")
            self.show_notice(f"Người chơi {guest} đã vào phòng của bạn!", color="#34D399")
        elif evt == EVT_ROOM_LEFT:
            leaver = msg.get("user", "?")
            self.show_notice(f"Người chơi {leaver} đã rời phòng.", color="#FBBF24")
            self.refresh_rooms()
        elif evt == EVT_CHALLENGED:
            self._handle_incoming_challenge(msg)
        elif evt == EVT_CHALLENGE_DECLINED:
            user = msg.get("user", "?")
            if self._outgoing_target == user:
                self._set_outgoing_challenge(None)
            self.show_notice(f"{user} đã từ chối lời thách đấu của bạn.", color="#FBBF24")
        elif evt == EVT_CHALLENGE_EXPIRED:
            user = str(msg.get("user", ""))
            if self._outgoing_target == user:
                self._set_outgoing_challenge(None)
            dlg = self._incoming_dialogs.get(user)
            if dlg is not None:
                dlg.close_safely()
            self.show_notice(
                f"Lời thách đấu với {user or 'đối thủ'} đã hết hạn hoặc bị hủy.",
                color="#FBBF24",
            )
        elif evt == EVT_GAME_START:
            self._handle_game_start(msg)

    def _handle_status_change(self, msg: dict[str, Any]) -> None:
        uname = msg.get("user")
        status = msg.get("status")
        if not isinstance(uname, str) or not isinstance(status, str):
            return

        if status == STATUS_OFFLINE:
            self.players_data.pop(uname, None)
            self._render_players()
            self.refresh_rooms()
            return

        if uname in self.players_data:
            self.players_data[uname]["status"] = status
            self._render_players()
        else:
            # Newly logged-in player: insert placeholder and fetch exact ELO via LIST_PLAYERS
            self.players_data[uname] = {"user": uname, "elo": DEFAULT_ELO, "status": status}
            self._render_players()
            self.refresh_players()

        if status in (STATUS_IN_ROOM, STATUS_IN_GAME, STATUS_IDLE):
            self.refresh_rooms()

    def _handle_incoming_challenge(self, msg: dict[str, Any]) -> None:
        if self._match_search_state != "idle":
            return
        challenger = msg.get("from")
        if not isinstance(challenger, str) or not challenger:
            return
        existing = self._incoming_dialogs.get(challenger)
        if existing is not None:
            existing.close_safely()

        dlg = IncomingChallengeDialog(
            self,
            challenger,
            on_accept=self._send_accept_challenge,
            on_decline=self._send_decline_challenge,
            on_close=lambda c: self._incoming_dialogs.pop(c, None),
        )
        self._incoming_dialogs[challenger] = dlg

    def sync_state_for_game_start(self) -> None:
        """Synchronize lobby state when entering a match from any screen."""
        self._reset_match_search()
        self._current_room_id = None
        self._local_status = STATUS_IN_GAME
        self._set_outgoing_challenge(None)
        for dlg in list(self._incoming_dialogs.values()):
            dlg.close_safely()
        self._incoming_dialogs.clear()

        if self.username in self.players_data:
            self.players_data[self.username]["status"] = STATUS_IN_GAME
        self._update_header()
        self._update_banners()
        self._render_players()
        self._render_rooms()

    def _handle_game_start(self, msg: dict[str, Any]) -> None:
        self.sync_state_for_game_start()

        if hasattr(self.app, "on_game_start"):
            self.app.on_game_start(msg)

    def return_from_match(self, new_elo: int | None = None) -> None:
        """Restore IDLE lobby state after returning from BoardFrame."""
        self._reset_match_search()
        self._current_room_id = None
        self._local_status = STATUS_IDLE
        self._set_outgoing_challenge(None)
        if new_elo is not None:
            self.elo = int(new_elo)
        if self.username in self.players_data:
            self.players_data[self.username]["status"] = STATUS_IDLE
            if new_elo is not None:
                self.players_data[self.username]["elo"] = self.elo
        self._update_header()
        self._update_banners()
        self._render_players()
        self._render_rooms()
        self.refresh_players()
        self.refresh_rooms()
