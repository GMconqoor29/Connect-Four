"""6x7 Connect Four game board screen, Game Controls, and Game Over dialog (M3–M4)."""

from __future__ import annotations

import tkinter as tk
import time
from tkinter import messagebox
from typing import Any, Callable

import customtkinter as ctk

from protocol_const import (
    BOARD_COLS,
    BOARD_ROWS,
    CELL_EMPTY,
    CELL_RED,
    CELL_YELLOW,
    CMD_DRAW_ACCEPT,
    CMD_DRAW_DECLINE,
    CMD_DRAW_OFFER,
    CMD_MOVE,
    CMD_PAUSE_ACCEPT,
    CMD_PAUSE_DECLINE,
    CMD_PAUSE_OFFER,
    CMD_REMATCH,
    CMD_REMATCH_DECLINE,
    CMD_RESIGN,
    CMD_RESUME,
    CMD_SYNC,
    COLOR_RED,
    COLOR_YELLOW,
    CONNECT_TARGET,
    DEFAULT_TURN_TIME_SEC,
    ERR_INVALID_STATE,
    ERR_PLAYER_NOT_FOUND,
    EVT_DRAW_DECLINED,
    EVT_DRAW_OFFERED,
    EVT_GAME_OVER,
    EVT_GAME_START,
    EVT_OPP_MOVE,
    EVT_PAUSED,
    EVT_PAUSE_DECLINED,
    EVT_PAUSE_OFFERED,
    EVT_RESUMED,
    EVT_REMATCH_DECLINED,
    EVT_REMATCH_OFFERED,
    REASON_BOARD_FULL,
    REASON_CONNECT4,
    REASON_DISCONNECT,
    REASON_DRAW_AGREED,
    REASON_RESIGN,
    REASON_TIMEOUT,
    RESULT_DRAW,
    RESULT_LOSS,
    RESULT_WIN,
    format_error_message,
    is_bot_user,
    opposite_color,
)
from turn_clock import TurnClock

_REASON_TEXT: dict[str, str] = {
    REASON_CONNECT4: "Đủ 4 quân liên tiếp",
    REASON_BOARD_FULL: "Bàn cờ đã đầy (42 quân)",
    REASON_RESIGN: "Một bên đã đầu hàng",
    REASON_DRAW_AGREED: "Hai bên đồng ý hòa",
    REASON_DISCONNECT: "Một bên mất kết nối",
    REASON_TIMEOUT: "Hết thời gian lượt đi",
}

_RESULT_STYLE: dict[str, tuple[str, str]] = {
    RESULT_WIN: ("CHIẾN THẮNG!", "#34D399"),
    RESULT_LOSS: ("THẤT BẠI", "#F87171"),
    RESULT_DRAW: ("HÒA NHAU", "#FBBF24"),
}


def server_row_to_canvas_row(server_row: int) -> int:
    """Convert server row index (0=bottom..5=top) to canvas row (0=top..5=bottom)."""
    if not (0 <= server_row < BOARD_ROWS):
        raise ValueError(f"server_row out of range: {server_row}")
    return BOARD_ROWS - 1 - server_row


def parse_sync_board(rows: list[str]) -> list[list[str]]:
    """Parse SYNC 6-string board (rows[0]=top row 5 .. rows[5]=bottom row 0)."""
    if not isinstance(rows, list) or len(rows) != BOARD_ROWS:
        raise ValueError(f"SYNC board must contain {BOARD_ROWS} rows")

    grid: list[list[str]] = [["" for _ in range(BOARD_COLS)] for _ in range(BOARD_ROWS)]
    for canvas_row, row_str in enumerate(rows):
        if not isinstance(row_str, str) or len(row_str) != BOARD_COLS:
            raise ValueError(f"SYNC row {canvas_row} must be a {BOARD_COLS}-char string")
        server_row = BOARD_ROWS - 1 - canvas_row
        for col, ch in enumerate(row_str):
            if ch == CELL_EMPTY:
                grid[server_row][col] = ""
            elif ch == CELL_RED:
                grid[server_row][col] = COLOR_RED
            elif ch == CELL_YELLOW:
                grid[server_row][col] = COLOR_YELLOW
            else:
                raise ValueError(f"Invalid SYNC cell character: {ch!r}")
    return grid


def find_winning_cells(grid: list[list[str]], color: str) -> list[tuple[int, int]]:
    """Return sorted unique (server_row, col) cells forming >= 4 in a row for ``color``."""
    if color not in (COLOR_RED, COLOR_YELLOW):
        return []
    if len(grid) != BOARD_ROWS or any(len(r) != BOARD_COLS for r in grid):
        return []

    winning: set[tuple[int, int]] = set()
    directions = ((0, 1), (1, 0), (1, 1), (1, -1))
    for r in range(BOARD_ROWS):
        for c in range(BOARD_COLS):
            if grid[r][c] != color:
                continue
            for dr, dc in directions:
                run = [(r, c)]
                nr, nc = r + dr, c + dc
                while (
                    0 <= nr < BOARD_ROWS
                    and 0 <= nc < BOARD_COLS
                    and grid[nr][nc] == color
                ):
                    run.append((nr, nc))
                    nr += dr
                    nc += dc
                if len(run) >= CONNECT_TARGET:
                    winning.update(run)
    return sorted(winning)


def format_game_over_reason(reason: str) -> str:
    """Map protocol GAME_OVER reason to a Vietnamese description."""
    return _REASON_TEXT.get(reason, reason or "Kết thúc ván đấu")


def format_elo_delta(delta: int) -> str:
    """Format signed ELO delta for display (e.g. +16, -16, 0)."""
    if delta > 0:
        return f"+{delta}"
    return str(delta)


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


class DrawOfferDialog(ctk.CTkToplevel):
    """Popup shown when receiving ``EVT_DRAW_OFFERED`` from opponent."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        opponent: str,
        on_accept: Callable[[], None],
        on_decline: Callable[[], None],
        on_close: Callable[[], None],
    ) -> None:
        super().__init__(master)
        self._on_accept = on_accept
        self._on_decline = on_decline
        self._on_close_cb = on_close
        self._closed = False
        self._busy = False

        self.title("Đề nghị hòa")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        _center_toplevel(self, master, 360, 190)
        self.protocol("WM_DELETE_WINDOW", self._on_window_close)

        self.grid_columnconfigure(0, weight=1)
        card = ctk.CTkFrame(self, corner_radius=12)
        card.grid(row=0, column=0, padx=18, pady=18, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Đối thủ xin hòa",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color="#FBBF24",
        ).grid(row=0, column=0, padx=18, pady=(14, 6))

        ctk.CTkLabel(
            card,
            text=f"{opponent} đề nghị kết thúc ván đấu với kết quả hòa.",
            font=ctk.CTkFont(size=13),
            wraplength=300,
            justify="center",
        ).grid(row=1, column=0, padx=18, pady=(0, 14))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=2, column=0, padx=18, pady=(0, 14), sticky="ew")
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
            text="Đồng ý hòa",
            fg_color="#059669",
            hover_color="#047857",
            font=ctk.CTkFont(weight="bold"),
            command=self._handle_accept,
        )
        self.accept_btn.grid(row=0, column=1, padx=(6, 0), sticky="ew")

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if self._closed or not self.winfo_exists():
            return
        state = "disabled" if busy else "normal"
        self.accept_btn.configure(state=state)
        self.decline_btn.configure(state=state)

    def _on_window_close(self) -> None:
        if self._busy:
            return
        self._handle_decline()

    def _handle_accept(self) -> None:
        if self._busy or self._closed:
            return
        self.set_busy(True)
        self._on_accept()

    def _handle_decline(self) -> None:
        if self._busy or self._closed:
            return
        self.set_busy(True)
        self._on_decline()

    def close_safely(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._on_close_cb()
        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:
            pass


class RematchOfferDialog(ctk.CTkToplevel):
    """Popup shown when receiving ``EVT_REMATCH_OFFERED`` while GameOverDialog is closed."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        opponent: str,
        on_accept: Callable[[], None],
        on_decline: Callable[[], None],
        on_close: Callable[[], None],
    ) -> None:
        super().__init__(master)
        self._on_accept = on_accept
        self._on_decline = on_decline
        self._on_close_cb = on_close
        self._closed = False
        self._busy = False

        self.title("Lời mời đấu lại")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        _center_toplevel(self, master, 380, 195)
        self.protocol("WM_DELETE_WINDOW", self._on_window_close)

        self.grid_columnconfigure(0, weight=1)
        card = ctk.CTkFrame(self, corner_radius=12)
        card.grid(row=0, column=0, padx=18, pady=18, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            card,
            text="Lời mời đấu lại",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color="#34D399",
        ).grid(row=0, column=0, padx=18, pady=(14, 6))

        ctk.CTkLabel(
            card,
            text=f"{opponent} muốn đấu lại với bạn!",
            font=ctk.CTkFont(size=13),
            wraplength=320,
            justify="center",
        ).grid(row=1, column=0, padx=18, pady=(0, 14))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=2, column=0, padx=18, pady=(0, 14), sticky="ew")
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
            text="Chấp nhận đấu lại",
            fg_color="#059669",
            hover_color="#047857",
            font=ctk.CTkFont(weight="bold"),
            command=self._handle_accept,
        )
        self.accept_btn.grid(row=0, column=1, padx=(6, 0), sticky="ew")

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        if self._closed or not self.winfo_exists():
            return
        state = "disabled" if busy else "normal"
        self.accept_btn.configure(state=state)
        self.decline_btn.configure(state=state)

    def _on_window_close(self) -> None:
        """Close dialog without declining so the rematch offer remains active on BoardFrame."""
        if self._busy:
            return
        self.close_safely()

    def _handle_accept(self) -> None:
        if self._busy or self._closed:
            return
        self.set_busy(True)
        self._on_accept()

    def _handle_decline(self) -> None:
        if self._busy or self._closed:
            return
        self.set_busy(True)
        self._on_decline()

    def close_safely(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._on_close_cb()
        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:
            pass


class GameOverDialog(ctk.CTkToplevel):
    """Modal summary shown when receiving ``EVT_GAME_OVER``."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        game_id: int | str,
        result: str,
        reason: str,
        elo_delta: int,
        new_elo: int,
        on_rematch: Callable[[], None],
        on_replay: Callable[[], None],
        on_return_lobby: Callable[[], None],
        on_close: Callable[[], None],
    ) -> None:
        super().__init__(master)
        self._on_rematch = on_rematch
        self._on_replay = on_replay
        self._on_return_lobby = on_return_lobby
        self._on_close_cb = on_close
        self._closed = False

        self.title(f"Kết quả ván #{game_id}")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        _center_toplevel(self, master, 430, 330)
        self.protocol("WM_DELETE_WINDOW", self.close_safely)

        self.grid_columnconfigure(0, weight=1)
        card = ctk.CTkFrame(self, corner_radius=12)
        card.grid(row=0, column=0, padx=18, pady=18, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)

        title_text, title_color = _RESULT_STYLE.get(result, ("KẾT THÚC", "#93C5FD"))
        ctk.CTkLabel(
            card,
            text=title_text,
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=title_color,
        ).grid(row=0, column=0, padx=20, pady=(18, 4))

        ctk.CTkLabel(
            card,
            text=f"Ván #{game_id} — {format_game_over_reason(reason)}",
            font=ctk.CTkFont(size=13),
            wraplength=370,
            justify="center",
        ).grid(row=1, column=0, padx=20, pady=(0, 12))

        delta_str = format_elo_delta(elo_delta)
        elo_color = "#34D399" if elo_delta > 0 else ("#F87171" if elo_delta < 0 else "#93C5FD")
        elo_box = ctk.CTkFrame(card, corner_radius=10)
        elo_box.grid(row=2, column=0, padx=24, pady=(0, 10), sticky="ew")
        elo_box.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkLabel(
            elo_box,
            text=f"Biến động ELO: {delta_str}",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=elo_color,
        ).grid(row=0, column=0, padx=12, pady=10)
        ctk.CTkLabel(
            elo_box,
            text=f"ELO mới: {new_elo}",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).grid(row=0, column=1, padx=12, pady=10)

        self.rematch_status_label = ctk.CTkLabel(
            card,
            text="",
            font=ctk.CTkFont(size=12),
            text_color="#93C5FD",
            wraplength=370,
            justify="center",
        )
        self.rematch_status_label.grid(row=3, column=0, padx=20, pady=(0, 8))

        btn_row_top = ctk.CTkFrame(card, fg_color="transparent")
        btn_row_top.grid(row=4, column=0, padx=20, pady=(0, 8), sticky="ew")
        btn_row_top.grid_columnconfigure((0, 1), weight=1)

        self.rematch_btn = ctk.CTkButton(
            btn_row_top,
            text="Đấu lại",
            fg_color="#059669",
            hover_color="#047857",
            font=ctk.CTkFont(weight="bold"),
            command=self._handle_rematch,
        )
        self.rematch_btn.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        self.replay_btn = ctk.CTkButton(
            btn_row_top,
            text="Xem lại ván",
            command=self._handle_replay,
        )
        self.replay_btn.grid(row=0, column=1, padx=(6, 0), sticky="ew")

        btn_row_bottom = ctk.CTkFrame(card, fg_color="transparent")
        btn_row_bottom.grid(row=5, column=0, padx=20, pady=(0, 16), sticky="ew")
        btn_row_bottom.grid_columnconfigure((0, 1), weight=1)

        self.inspect_btn = ctk.CTkButton(
            btn_row_bottom,
            text="Xem lại bàn cờ",
            fg_color=("gray70", "gray30"),
            hover_color=("gray60", "gray40"),
            command=self.close_safely,
        )
        self.inspect_btn.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        self.lobby_btn = ctk.CTkButton(
            btn_row_bottom,
            text="Về sảnh",
            fg_color="#374151",
            hover_color="#4B5563",
            font=ctk.CTkFont(weight="bold"),
            command=self._handle_return_lobby,
        )
        self.lobby_btn.grid(row=0, column=1, padx=(6, 0), sticky="ew")

    def update_rematch_ui(
        self,
        status_text: str,
        *,
        status_color: str = "#93C5FD",
        btn_text: str | None = None,
        btn_enabled: bool | None = None,
    ) -> None:
        if self._closed or not self.winfo_exists():
            return
        self.rematch_status_label.configure(text=status_text, text_color=status_color)
        if btn_text is not None:
            self.rematch_btn.configure(text=btn_text)
        if btn_enabled is not None:
            self.rematch_btn.configure(state="normal" if btn_enabled else "disabled")

    def _handle_rematch(self) -> None:
        self._on_rematch()

    def _handle_replay(self) -> None:
        self._on_replay()

    def _handle_return_lobby(self) -> None:
        self.close_safely()
        self._on_return_lobby()

    def close_safely(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._on_close_cb()
        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:
            pass


class BoardFrame(ctk.CTkFrame):
    """6x7 Connect Four gameplay screen handling MOVE, OPP_MOVE, SYNC, timer, and GAME_OVER."""

    CELL_SIZE = 72
    CELL_PAD = 8
    PREVIEW_HEIGHT = 64
    BOARD_BG = "#1D4ED8"
    CANVAS_BG = "#0F172A"
    EMPTY_SLOT_COLOR = "#0B1120"
    HOVER_COL_BG = "#1E40AF"
    ANIM_INTERVAL_MS = 15

    _DISC_COLORS: dict[str, tuple[str, str]] = {
        COLOR_RED: ("#EF4444", "#FCA5A5"),
        COLOR_YELLOW: ("#FACC15", "#FEF08A"),
    }
    _PREVIEW_COLORS: dict[str, str] = {
        COLOR_RED: "#7F1D1D",
        COLOR_YELLOW: "#713F12",
    }

    def __init__(self, master: ctk.CTkBaseClass, app: Any) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app

        self.game_id: int = 0
        self.my_username: str = ""
        self.opponent_username: str = ""
        self.my_elo: int = 1200
        self.opponent_elo: int | None = None
        self.my_color: str = COLOR_RED
        self.opp_color: str = COLOR_YELLOW
        self.current_turn: str = COLOR_RED
        self.turn_time: int = DEFAULT_TURN_TIME_SEC
        self.remaining_sec: int = DEFAULT_TURN_TIME_SEC
        self._turn_clock = TurnClock()
        self._is_paused = False
        self._pause_offered_by_me = False
        self._pause_request_in_flight = False
        self._pause_dialog: ctk.CTkToplevel | None = None
        self._pause_deadline: float | None = None
        self._pause_overlay_after: str | None = None
        self.game_over: bool = False

        self.grid_state: list[list[str]] = [
            ["" for _ in range(BOARD_COLS)] for _ in range(BOARD_ROWS)
        ]
        self.last_move: tuple[int, int] | None = None
        self.winning_cells: set[tuple[int, int]] = set()
        self._hover_col: int | None = None
        self._move_in_flight: bool = False

        self._draw_offered_by_me: bool = False
        self._rematch_offered_by_me: bool = False
        self._rematch_offered_by_opp: bool = False
        self._rematch_unavailable: bool = False

        self._timer_id: str | None = None
        self._anim_id: str | None = None
        self._anim_state: dict[str, Any] | None = None
        self._draw_dialog: DrawOfferDialog | None = None
        self._rematch_dialog: RematchOfferDialog | None = None
        self._game_over_dialog: GameOverDialog | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_ui()

    def _build_ui(self) -> None:
        # 1) Top 3-column player & turn header
        header = ctk.CTkFrame(self, corner_radius=12)
        header.grid(row=0, column=0, padx=16, pady=(14, 8), sticky="ew")
        header.grid_columnconfigure((0, 1, 2), weight=1, uniform="board_hdr")

        self.red_card = ctk.CTkFrame(header, corner_radius=10, border_width=2, border_color="#334155")
        self.red_card.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")
        self.red_title_label = ctk.CTkLabel(
            self.red_card,
            text="ĐỎ (RED)",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#F87171",
        )
        self.red_title_label.pack(anchor="w", padx=12, pady=(8, 0))
        self.red_name_label = ctk.CTkLabel(
            self.red_card,
            text="—",
            font=ctk.CTkFont(size=15, weight="bold"),
        )
        self.red_name_label.pack(anchor="w", padx=12)
        self.red_elo_label = ctk.CTkLabel(
            self.red_card,
            text="ELO: —",
            font=ctk.CTkFont(size=12),
            text_color=("gray45", "gray65"),
        )
        self.red_elo_label.pack(anchor="w", padx=12, pady=(0, 8))

        center_card = ctk.CTkFrame(header, fg_color="transparent")
        center_card.grid(row=0, column=1, padx=8, pady=8, sticky="nsew")
        self.match_id_label = ctk.CTkLabel(
            center_card,
            text="Ván #—",
            font=ctk.CTkFont(size=12),
            text_color=("gray45", "gray65"),
        )
        self.match_id_label.pack(pady=(4, 2))
        self.turn_badge = ctk.CTkLabel(
            center_card,
            text="Đang chờ",
            font=ctk.CTkFont(size=16, weight="bold"),
        )
        self.turn_badge.pack(pady=2)
        self.timer_label = ctk.CTkLabel(
            center_card,
            text="—",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color="#93C5FD",
        )
        self.timer_label.pack(pady=(2, 4))

        self.yellow_card = ctk.CTkFrame(header, corner_radius=10, border_width=2, border_color="#334155")
        self.yellow_card.grid(row=0, column=2, padx=10, pady=10, sticky="nsew")
        self.yellow_title_label = ctk.CTkLabel(
            self.yellow_card,
            text="VÀNG (YELLOW)",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#FACC15",
        )
        self.yellow_title_label.pack(anchor="e", padx=12, pady=(8, 0))
        self.yellow_name_label = ctk.CTkLabel(
            self.yellow_card,
            text="—",
            font=ctk.CTkFont(size=15, weight="bold"),
        )
        self.yellow_name_label.pack(anchor="e", padx=12)
        self.yellow_elo_label = ctk.CTkLabel(
            self.yellow_card,
            text="ELO: —",
            font=ctk.CTkFont(size=12),
            text_color=("gray45", "gray65"),
        )
        self.yellow_elo_label.pack(anchor="e", padx=12, pady=(0, 8))

        # 2) Center 6x7 Canvas
        board_container = ctk.CTkFrame(self, corner_radius=12)
        board_container.grid(row=1, column=0, padx=16, pady=4, sticky="nsew")
        board_container.grid_columnconfigure(0, weight=1)
        board_container.grid_rowconfigure(0, weight=1)

        canvas_w = BOARD_COLS * self.CELL_SIZE
        canvas_h = self.PREVIEW_HEIGHT + BOARD_ROWS * self.CELL_SIZE
        self.canvas = tk.Canvas(
            board_container,
            width=canvas_w,
            height=canvas_h,
            bg=self.CANVAS_BG,
            highlightthickness=0,
            cursor="hand2",
        )
        self.canvas.grid(row=0, column=0, padx=12, pady=12)
        self.canvas.bind("<Motion>", self._on_canvas_motion)
        self.canvas.bind("<Leave>", self._on_canvas_leave)
        self.canvas.bind("<Button-1>", self._on_canvas_click)

        self.pause_overlay = ctk.CTkFrame(board_container, corner_radius=14, fg_color="#172554")
        self.pause_overlay_label = ctk.CTkLabel(self.pause_overlay, text="Ván đấu đang tạm dừng", font=ctk.CTkFont(size=18, weight="bold"))
        self.pause_overlay_label.pack(padx=28, pady=(18, 8))
        self.resume_btn = ctk.CTkButton(self.pause_overlay, text="Tiếp tục", command=self.request_resume)
        self.resume_btn.pack(pady=(0, 18))

        # 3) Bottom notice & controls bar (extensible for M4/M5)
        footer = ctk.CTkFrame(self, corner_radius=12)
        footer.grid(row=2, column=0, padx=16, pady=(6, 14), sticky="ew")
        footer.grid_columnconfigure(0, weight=1)

        self.notice_label = ctk.CTkLabel(
            footer,
            text="",
            font=ctk.CTkFont(size=12),
            text_color="#93C5FD",
        )
        self.notice_label.grid(row=0, column=0, padx=14, pady=(8, 2), sticky="w")

        self.controls_frame = ctk.CTkFrame(footer, fg_color="transparent")
        self.controls_frame.grid(row=1, column=0, padx=14, pady=(2, 10), sticky="ew")

        self.sync_btn = ctk.CTkButton(
            self.controls_frame,
            text="Đồng bộ (SYNC)",
            width=130,
            command=self.request_sync,
        )
        self.sync_btn.pack(side="left", padx=(0, 6))

        self.draw_btn = ctk.CTkButton(
            self.controls_frame,
            text="Xin hòa",
            width=100,
            fg_color="#D97706",
            hover_color="#B45309",
            command=self.request_draw_offer,
        )
        self.draw_btn.pack(side="left", padx=6)

        self.pause_btn = ctk.CTkButton(self.controls_frame, text="Tạm dừng", width=100, command=self.request_pause_offer)
        self.pause_btn.pack(side="left", padx=6)

        self.resign_btn = ctk.CTkButton(
            self.controls_frame,
            text="Đầu hàng",
            width=100,
            fg_color="#DC2626",
            hover_color="#B91C1C",
            command=self.request_resign,
        )
        self.resign_btn.pack(side="left", padx=6)

        self.rematch_btn = ctk.CTkButton(
            self.controls_frame,
            text="Đấu lại",
            width=116,
            fg_color="#059669",
            hover_color="#047857",
            state="disabled",
            command=self.request_rematch,
        )
        self.rematch_btn.pack(side="left", padx=6)

        self.replay_btn = ctk.CTkButton(
            self.controls_frame,
            text="Xem lại ván",
            width=112,
            state="disabled",
            command=self.request_replay,
        )
        self.replay_btn.pack(side="left", padx=6)

        self.return_lobby_btn = ctk.CTkButton(
            self.controls_frame,
            text="Về sảnh",
            width=110,
            state="disabled",
            command=self._handle_return_lobby,
        )
        self.return_lobby_btn.pack(side="right")

    # ------------------------------------------------------------------
    # Match Lifecycle
    # ------------------------------------------------------------------

    def start_match(
        self,
        game_start_msg: dict[str, Any],
        *,
        my_username: str,
        my_elo: int,
        opp_elo: int | None = None,
    ) -> None:
        """Initialize board state from ``EVT_GAME_START`` payload."""
        self.cleanup()

        self.game_id = int(game_start_msg.get("game_id", 0))
        self.my_username = my_username
        self.opponent_username = str(game_start_msg.get("opponent", "Đối thủ"))
        self.my_elo = my_elo
        self.opponent_elo = opp_elo

        my_color = str(game_start_msg.get("color", COLOR_RED))
        self.my_color = my_color if my_color in (COLOR_RED, COLOR_YELLOW) else COLOR_RED
        self.opp_color = opposite_color(self.my_color) or COLOR_YELLOW
        self.current_turn = COLOR_RED
        self.turn_time = int(game_start_msg.get("turn_time", DEFAULT_TURN_TIME_SEC))
        self.remaining_sec = self.turn_time
        self.game_over = False
        self._is_paused = False
        self._pause_offered_by_me = False
        self._pause_request_in_flight = False

        self.grid_state = [["" for _ in range(BOARD_COLS)] for _ in range(BOARD_ROWS)]
        self.last_move = None
        self.winning_cells = set()
        self._hover_col = None
        self._move_in_flight = False
        self._draw_offered_by_me = False
        self._rematch_offered_by_me = False
        self._rematch_offered_by_opp = False
        self._rematch_unavailable = False

        self._refresh_controls_state()
        self._set_notice(
            "Đến lượt bạn! Hãy chọn cột để thả quân."
            if self.current_turn == self.my_color
            else f"Đang chờ {self.opponent_username} đi nước đầu tiên...",
            color="#93C5FD",
        )
        self._update_header()
        self._draw_board()
        self._start_turn_timer()

    def cleanup(self) -> None:
        """Cancel active timers/animations and close any open dialogs."""
        self._stop_turn_timer()
        self._clear_pause_ui()
        self._cancel_animation(commit=False)
        if self._draw_dialog is not None:
            self._draw_dialog.close_safely()
            self._draw_dialog = None
        self._close_rematch_dialog()
        if self._game_over_dialog is not None:
            self._game_over_dialog.close_safely()
            self._game_over_dialog = None
        self._move_in_flight = False

    def _close_rematch_dialog(self) -> None:
        if self._rematch_dialog is not None:
            self._rematch_dialog.close_safely()
            self._rematch_dialog = None

    def _clear_rematch_dialog(self) -> None:
        self._rematch_dialog = None

    def _refresh_controls_state(self) -> None:
        is_bot = is_bot_user(self.opponent_username)
        if self.game_over:
            self.sync_btn.configure(state="disabled")
            self.draw_btn.configure(state="disabled")
            self.pause_btn.configure(state="disabled")
            self.resign_btn.configure(state="disabled")
            self.replay_btn.configure(state="normal")
            self.return_lobby_btn.configure(state="normal")

            if self._rematch_unavailable:
                self.rematch_btn.configure(text="Đấu lại", state="disabled")
            elif self._rematch_offered_by_me:
                self.rematch_btn.configure(text="Đang chờ...", state="disabled")
            elif self._rematch_offered_by_opp:
                self.rematch_btn.configure(text="Chấp nhận đấu lại", state="normal")
            else:
                self.rematch_btn.configure(text="Đấu lại", state="normal")
        else:
            self.sync_btn.configure(state="normal")
            self.resign_btn.configure(state="normal")
            self.draw_btn.configure(
                state="disabled" if (is_bot or self._draw_offered_by_me or self._is_paused) else "normal"
            )
            self.pause_btn.configure(state="disabled" if (self._is_paused or self._pause_offered_by_me or self._pause_request_in_flight) else "normal")
            self.rematch_btn.configure(text="Đấu lại", state="disabled")
            self.replay_btn.configure(state="disabled")
            self.return_lobby_btn.configure(state="disabled")

    def _set_notice(self, message: str, *, color: str = "#93C5FD") -> None:
        self.notice_label.configure(text=message, text_color=color)

    def _update_header(self) -> None:
        if self.my_color == COLOR_RED:
            red_name = f"{self.my_username} (Bạn)"
            red_elo = f"ELO: {self.my_elo}"
            yellow_name = self.opponent_username
            yellow_elo = f"ELO: {self.opponent_elo}" if self.opponent_elo is not None else "ELO: —"
        else:
            red_name = self.opponent_username
            red_elo = f"ELO: {self.opponent_elo}" if self.opponent_elo is not None else "ELO: —"
            yellow_name = f"{self.my_username} (Bạn)"
            yellow_elo = f"ELO: {self.my_elo}"

        self.red_name_label.configure(text=red_name)
        self.red_elo_label.configure(text=red_elo)
        self.yellow_name_label.configure(text=yellow_name)
        self.yellow_elo_label.configure(text=yellow_elo)
        self.match_id_label.configure(text=f"Ván #{self.game_id}")

        if self.game_over:
            self.turn_badge.configure(text="Ván đấu đã kết thúc", text_color="#94A3B8")
            self.red_card.configure(border_color="#334155")
            self.yellow_card.configure(border_color="#334155")
        elif self.current_turn == self.my_color:
            self.turn_badge.configure(text="Lượt của bạn", text_color="#34D399")
        else:
            self.turn_badge.configure(text=f"Lượt của {self.opponent_username}", text_color="#FBBF24")

        if not self.game_over:
            self.red_card.configure(
                border_color="#EF4444" if self.current_turn == COLOR_RED else "#334155"
            )
            self.yellow_card.configure(
                border_color="#FACC15" if self.current_turn == COLOR_YELLOW else "#334155"
            )

        self._render_timer_label()

    def _render_timer_label(self) -> None:
        remaining = self._turn_clock.remaining_seconds()
        if remaining is not None:
            self.remaining_sec = remaining
        if self.turn_time <= 0:
            self.timer_label.configure(text="Không giới hạn", text_color="#93C5FD")
            return
        if self.game_over:
            self.timer_label.configure(text="Đã dừng", text_color="#94A3B8")
            return
        color = "#F87171" if self.remaining_sec <= 5 else "#93C5FD"
        self.timer_label.configure(text=f"Còn {self.remaining_sec}s", text_color=color)

    # ------------------------------------------------------------------
    # Countdown Timer
    # ------------------------------------------------------------------

    def _stop_turn_timer(self) -> None:
        if self._timer_id is not None:
            try:
                self.after_cancel(self._timer_id)
            except Exception:
                pass
            self._timer_id = None

    def _start_turn_timer(self) -> None:
        self._stop_turn_timer()
        self._turn_clock.reset(self.turn_time)
        if self.turn_time <= 0 or self.game_over:
            self._render_timer_label()
            return
        self._render_timer_label()
        self._timer_id = self.after(1000, self._tick_turn_timer)

    def _tick_turn_timer(self) -> None:
        self._timer_id = None
        if self.game_over or self._is_paused or self.turn_time <= 0 or not self.winfo_exists():
            return
        self._render_timer_label()
        if self.remaining_sec > 0:
            self._timer_id = self.after(1000, self._tick_turn_timer)

    # ------------------------------------------------------------------
    # Canvas Drawing & Drop Animation
    # ------------------------------------------------------------------

    def _col_from_x(self, x: float) -> int | None:
        col = int(x // self.CELL_SIZE)
        if 0 <= col < BOARD_COLS:
            return col
        return None

    def _on_canvas_motion(self, event: tk.Event[Any]) -> None:
        col = self._col_from_x(event.x)
        if col != self._hover_col:
            self._hover_col = col
            self._draw_board()

    def _on_canvas_leave(self, _event: tk.Event[Any]) -> None:
        if self._hover_col is not None:
            self._hover_col = None
            self._draw_board()

    def _on_canvas_click(self, event: tk.Event[Any]) -> None:
        col = self._col_from_x(event.x)
        if col is not None:
            self.submit_move(col)

    def _draw_board(self) -> None:
        self.canvas.delete("all")
        total_w = BOARD_COLS * self.CELL_SIZE
        board_y0 = self.PREVIEW_HEIGHT
        board_h = BOARD_ROWS * self.CELL_SIZE

        # Board background
        self.canvas.create_rectangle(
            0, board_y0, total_w, board_y0 + board_h, fill=self.BOARD_BG, outline=""
        )

        # Hover column highlight + preview disc
        can_interact = (
            not self.game_over
            and not self._is_paused
            and self.current_turn == self.my_color
            and not self._move_in_flight
        )
        if can_interact and self._hover_col is not None:
            x0 = self._hover_col * self.CELL_SIZE
            self.canvas.create_rectangle(
                x0, board_y0, x0 + self.CELL_SIZE, board_y0 + board_h, fill=self.HOVER_COL_BG, outline=""
            )
            if self.grid_state[BOARD_ROWS - 1][self._hover_col] == "":
                fill = self._PREVIEW_COLORS[self.my_color]
                outline = self._DISC_COLORS[self.my_color][1]
                self.canvas.create_oval(
                    x0 + self.CELL_PAD,
                    self.CELL_PAD,
                    x0 + self.CELL_SIZE - self.CELL_PAD,
                    self.PREVIEW_HEIGHT - self.CELL_PAD,
                    fill=fill,
                    outline=outline,
                    width=2,
                )

        # Grid cells (canvas_row = 5 - server_row)
        for server_row in range(BOARD_ROWS):
            canvas_row = server_row_to_canvas_row(server_row)
            y0 = board_y0 + canvas_row * self.CELL_SIZE + self.CELL_PAD
            y1 = board_y0 + (canvas_row + 1) * self.CELL_SIZE - self.CELL_PAD
            for col in range(BOARD_COLS):
                x0 = col * self.CELL_SIZE + self.CELL_PAD
                x1 = (col + 1) * self.CELL_SIZE - self.CELL_PAD
                cell = self.grid_state[server_row][col]
                if (
                    self._anim_state is not None
                    and server_row == self._anim_state["row"]
                    and col == self._anim_state["col"]
                ):
                    cell = ""
                if cell in self._DISC_COLORS:
                    fill, outline = self._DISC_COLORS[cell]
                    width = 2
                else:
                    fill = self.EMPTY_SLOT_COLOR
                    outline = "#1E293B"
                    width = 1

                if (server_row, col) in self.winning_cells:
                    outline = "#FFFFFF"
                    width = 4
                elif self.last_move == (server_row, col):
                    outline = "#E2E8F0"
                    width = 3

                self.canvas.create_oval(
                    x0, y0, x1, y1, fill=fill, outline=outline, width=width
                )

        # Active falling piece animation overlay
        if self._anim_state is not None:
            col = self._anim_state["col"]
            color = self._anim_state["color"]
            y_center = self._anim_state["y"]
            radius = (self.CELL_SIZE - 2 * self.CELL_PAD) / 2
            x_center = col * self.CELL_SIZE + self.CELL_SIZE / 2
            fill, outline = self._DISC_COLORS[color]
            self.canvas.create_oval(
                x_center - radius,
                y_center - radius,
                x_center + radius,
                y_center + radius,
                fill=fill,
                outline=outline,
                width=2,
            )

    def _cancel_animation(self, *, commit: bool) -> None:
        if self._anim_id is not None:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None
        if commit and self._anim_state is not None:
            row = self._anim_state["row"]
            col = self._anim_state["col"]
            color = self._anim_state["color"]
            self.grid_state[row][col] = color
            self.last_move = (row, col)
        self._anim_state = None

    def _apply_piece(self, col: int, row: int, color: str, *, animate: bool = True) -> None:
        if not (0 <= row < BOARD_ROWS and 0 <= col < BOARD_COLS):
            return
        self._cancel_animation(commit=True)
        self.grid_state[row][col] = color
        self.last_move = (row, col)

        if not animate or not self.winfo_exists():
            self._draw_board()
            return

        canvas_row = server_row_to_canvas_row(row)
        target_y = self.PREVIEW_HEIGHT + canvas_row * self.CELL_SIZE + self.CELL_SIZE / 2
        start_y = self.PREVIEW_HEIGHT / 2
        self._anim_state = {
            "col": col,
            "row": row,
            "color": color,
            "y": start_y,
            "target_y": target_y,
            "step": max(18.0, (target_y - start_y) / 8.0),
        }
        self._draw_board()
        self._anim_id = self.after(self.ANIM_INTERVAL_MS, self._step_animation)

    def _step_animation(self) -> None:
        self._anim_id = None
        if self._anim_state is None or not self.winfo_exists():
            return
        self._anim_state["y"] += self._anim_state["step"]
        if self._anim_state["y"] >= self._anim_state["target_y"]:
            self._cancel_animation(commit=True)
            self._draw_board()
            return
        self._draw_board()
        self._anim_id = self.after(self.ANIM_INTERVAL_MS, self._step_animation)

    # ------------------------------------------------------------------
    # Commands & Events
    # ------------------------------------------------------------------

    def submit_move(self, col: int) -> bool:
        """Send ``CMD_MOVE`` if local pre-checks pass. Does not mutate grid until server OK."""
        if self.game_over:
            return False
        if self._is_paused:
            return False
        if self.current_turn != self.my_color:
            self._set_notice("Chưa đến lượt của bạn.", color="#FBBF24")
            return False
        if self._move_in_flight:
            return False
        if not (0 <= col < BOARD_COLS):
            return False
        if self.grid_state[BOARD_ROWS - 1][col] != "":
            self._set_notice("Cột này đã đầy, hãy chọn cột khác.", color="#FBBF24")
            return False
        if not self.app.client.connected:
            self._set_notice("Chưa kết nối tới máy chủ.", color="#F87171")
            return False

        self._move_in_flight = True
        self._draw_board()
        try:
            self.app.client.send_command(
                CMD_MOVE,
                {"col": col},
                on_ok=self._on_move_ok,
                on_err=self._on_move_err,
            )
            return True
        except (ConnectionError, ValueError) as exc:
            self._move_in_flight = False
            self._set_notice(f"Không thể gửi nước đi: {exc}", color="#F87171")
            self._draw_board()
            return False

    def _clear_draw_offer_state(self) -> None:
        """Reset pending draw offer state on valid move (#24)."""
        self._draw_offered_by_me = False
        if self._draw_dialog is not None:
            self._draw_dialog.close_safely()
            self._draw_dialog = None
        self._refresh_controls_state()

    def _cancel_pause_offer(self) -> None:
        self._pause_offered_by_me = False
        self._close_pause_dialog()
        self._refresh_controls_state()

    def _close_pause_dialog(self) -> None:
        dialog = self._pause_dialog
        self._pause_dialog = None
        if dialog is None:
            return
        try:
            if dialog.winfo_exists():
                dialog.destroy()
        except tk.TclError:
            pass

    def _clear_pause_ui(self) -> None:
        self._cancel_pause_offer()
        self._is_paused = False
        self._pause_request_in_flight = False
        self._pause_deadline = None
        if self._pause_overlay_after is not None:
            self.after_cancel(self._pause_overlay_after)
            self._pause_overlay_after = None
        self.pause_overlay.place_forget()

    def _pause_error(self, msg: dict[str, Any]) -> None:
        self._pause_request_in_flight = False
        self._cancel_pause_offer()
        self._refresh_controls_state()
        self._set_notice(format_error_message(msg.get("code"), msg.get("reason")), color="#F87171")

    def request_pause_offer(self) -> None:
        if self.game_over or self._is_paused or self._pause_offered_by_me or self._pause_request_in_flight or not self.app.client.connected:
            return
        self._pause_request_in_flight = True
        self._refresh_controls_state()
        try:
            self.app.client.send_command(CMD_PAUSE_OFFER, on_ok=self._on_pause_offer_ok, on_err=self._pause_error)
        except ConnectionError as exc:
            self._pause_error({"reason": str(exc)})

    def _on_pause_offer_ok(self, _msg: dict[str, Any]) -> None:
        self._pause_request_in_flight = False
        if not self.game_over and not self._is_paused:
            self._pause_offered_by_me = True
            self._set_notice("Đang chờ đối thủ đồng ý tạm dừng.")
        self._refresh_controls_state()

    def _show_pause_offer(self) -> None:
        if self.game_over or self._is_paused:
            return
        self._cancel_pause_offer()
        dialog = ctk.CTkToplevel(self)
        dialog.title("Đề nghị tạm dừng")
        dialog.transient(self.winfo_toplevel())
        ctk.CTkLabel(dialog, text=f"{self.opponent_username} muốn tạm dừng ván đấu?", font=ctk.CTkFont(size=15)).pack(padx=22, pady=(20, 12))
        buttons = ctk.CTkFrame(dialog, fg_color="transparent")
        buttons.pack(padx=20, pady=(0, 20))
        ctk.CTkButton(buttons, text="Đồng ý", command=lambda: self._reply_pause(CMD_PAUSE_ACCEPT)).pack(side="left", padx=5)
        ctk.CTkButton(buttons, text="Từ chối", command=lambda: self._reply_pause(CMD_PAUSE_DECLINE)).pack(side="left", padx=5)
        dialog.protocol("WM_DELETE_WINDOW", lambda: self._reply_pause(CMD_PAUSE_DECLINE))
        self._pause_dialog = dialog

    def _reply_pause(self, command: str) -> None:
        if self._pause_dialog is None or self._pause_request_in_flight or not self.app.client.connected:
            return
        self._pause_request_in_flight = True
        try:
            self.app.client.send_command(command, on_ok=lambda _m: self._pause_reply_ok(), on_err=self._pause_error)
        except ConnectionError as exc:
            self._pause_error({"reason": str(exc)})

    def _pause_reply_ok(self) -> None:
        self._pause_request_in_flight = False
        self._close_pause_dialog()

    def _handle_paused(self) -> None:
        if self.game_over or self._is_paused:
            return
        self._cancel_pause_offer()
        self._is_paused = True
        self._turn_clock.freeze()
        self._stop_turn_timer()
        self._pause_deadline = time.monotonic() + 60
        if self._draw_dialog is not None:
            self._draw_dialog.close_safely()
            self._draw_dialog = None
        self.pause_overlay.place(relx=0.5, rely=0.5, anchor="center")
        self.pause_overlay.lift()
        self._tick_pause_overlay()
        self._render_timer_label()
        self._refresh_controls_state()
        self._draw_board()

    def _tick_pause_overlay(self) -> None:
        self._pause_overlay_after = None
        if not self._is_paused or self._pause_deadline is None:
            return
        remaining = max(0, int(self._pause_deadline - time.monotonic() + 0.999))
        self.pause_overlay_label.configure(text=f"Ván đấu đang tạm dừng — {remaining}s" if remaining else "Đang chờ máy chủ tiếp tục…")
        if remaining:
            self._pause_overlay_after = self.after(250, self._tick_pause_overlay)

    def request_resume(self) -> None:
        if not self._is_paused or self._pause_request_in_flight or not self.app.client.connected:
            return
        self._pause_request_in_flight = True
        self.resume_btn.configure(state="disabled")
        try:
            self.app.client.send_command(CMD_RESUME, on_ok=lambda _m: None, on_err=self._resume_error)
        except ConnectionError as exc:
            self._resume_error({"reason": str(exc)})

    def _resume_error(self, msg: dict[str, Any]) -> None:
        self._pause_request_in_flight = False
        self.resume_btn.configure(state="normal")
        self._set_notice(format_error_message(msg.get("code"), msg.get("reason")), color="#F87171")

    def _handle_resumed(self) -> None:
        if not self._is_paused:
            return
        self._is_paused = False
        self._pause_request_in_flight = False
        self._pause_deadline = None
        if self._pause_overlay_after is not None:
            self.after_cancel(self._pause_overlay_after)
            self._pause_overlay_after = None
        self.pause_overlay.place_forget()
        self.resume_btn.configure(state="normal")
        self._turn_clock.resume()
        self._render_timer_label()
        if self.turn_time > 0:
            self._timer_id = self.after(1000, self._tick_turn_timer)
        self._refresh_controls_state()
        self._draw_board()

    def _on_move_ok(self, msg: dict[str, Any]) -> None:
        self._cancel_pause_offer()
        self._move_in_flight = False
        col = msg.get("col")
        row = msg.get("row")
        if not isinstance(col, int) or not isinstance(row, int):
            return
        self._clear_draw_offer_state()
        self._apply_piece(col, row, self.my_color, animate=True)
        if not self.game_over:
            self.current_turn = self.opp_color
            self._set_notice(f"Đang chờ {self.opponent_username} đi...", color="#93C5FD")
            self._update_header()
            self._start_turn_timer()

    def _on_move_err(self, msg: dict[str, Any]) -> None:
        self._move_in_flight = False
        text = format_error_message(msg.get("code"), msg.get("reason"))
        self._set_notice(text, color="#F87171")
        self._draw_board()

    def request_sync(self) -> None:
        """Send ``CMD_SYNC`` to synchronize board state from authoritative server."""
        if self.game_over or not self.app.client.connected:
            return
        try:
            self.app.client.send_command(
                CMD_SYNC,
                on_ok=self._on_sync_ok,
                on_err=lambda m: self._set_notice(
                    format_error_message(m.get("code"), m.get("reason")), color="#F87171"
                ),
            )
        except ConnectionError as exc:
            self._set_notice(f"Lỗi đồng bộ bàn cờ: {exc}", color="#F87171")

    def _on_sync_ok(self, msg: dict[str, Any]) -> None:
        rows = msg.get("board")
        turn = msg.get("turn")
        try:
            parsed_grid = parse_sync_board(rows)
        except ValueError as exc:
            self._set_notice(f"Dữ liệu SYNC không hợp lệ: {exc}", color="#F87171")
            return

        self._cancel_animation(commit=False)
        self._move_in_flight = False
        self.grid_state = parsed_grid
        if turn in (COLOR_RED, COLOR_YELLOW):
            self.current_turn = turn
        self._set_notice("Đã đồng bộ bàn cờ với máy chủ.", color="#34D399")
        self._update_header()
        self._draw_board()

    def request_resign(self) -> None:
        """Confirm with user and send ``CMD_RESIGN``."""
        if self.game_over or not self.app.client.connected:
            return
        confirmed = messagebox.askyesno(
            "Xác nhận đầu hàng",
            "Bạn có chắc chắn muốn đầu hàng ván đấu này không?",
        )
        if not confirmed or self.game_over or not self.app.client.connected:
            return
        try:
            self.app.client.send_command(
                CMD_RESIGN,
                on_ok=lambda _m: self._set_notice("Đã gửi yêu cầu đầu hàng.", color="#FBBF24"),
                on_err=lambda m: self._set_notice(
                    format_error_message(m.get("code"), m.get("reason")), color="#F87171"
                ),
            )
        except ConnectionError as exc:
            self._set_notice(f"Lỗi đầu hàng: {exc}", color="#F87171")

    def request_draw_offer(self) -> None:
        """Send ``CMD_DRAW_OFFER`` to opponent."""
        if (
            self.game_over
            or self._is_paused
            or is_bot_user(self.opponent_username)
            or self._draw_offered_by_me
            or not self.app.client.connected
        ):
            return
        try:
            self.app.client.send_command(
                CMD_DRAW_OFFER,
                on_ok=self._on_draw_offer_ok,
                on_err=lambda m: self._set_notice(
                    format_error_message(m.get("code"), m.get("reason")), color="#F87171"
                ),
            )
        except ConnectionError as exc:
            self._set_notice(f"Lỗi xin hòa: {exc}", color="#F87171")

    def _on_draw_offer_ok(self, _msg: dict[str, Any]) -> None:
        if self.game_over:
            return
        self._draw_offered_by_me = True
        self._refresh_controls_state()
        self._set_notice(f"Đã gửi lời xin hòa tới {self.opponent_username}.", color="#FBBF24")

    def _send_draw_accept(self) -> None:
        if not self.app.client.connected:
            self._clear_draw_offer_state()
            return
        try:
            self.app.client.send_command(
                CMD_DRAW_ACCEPT,
                on_ok=lambda _m: self._clear_draw_offer_state(),
                on_err=self._on_draw_reply_err,
            )
        except ConnectionError as exc:
            self._clear_draw_offer_state()
            self._set_notice(f"Lỗi đồng ý hòa: {exc}", color="#F87171")

    def _send_draw_decline(self) -> None:
        if not self.app.client.connected:
            self._clear_draw_offer_state()
            return
        try:
            self.app.client.send_command(
                CMD_DRAW_DECLINE,
                on_ok=lambda _m: self._on_draw_decline_sent(),
                on_err=self._on_draw_reply_err,
            )
        except ConnectionError as exc:
            self._clear_draw_offer_state()
            self._set_notice(f"Lỗi từ chối hòa: {exc}", color="#F87171")

    def _on_draw_decline_sent(self) -> None:
        self._clear_draw_offer_state()
        self._set_notice("Đã từ chối lời xin hòa.", color="#93C5FD")

    def _on_draw_reply_err(self, msg: dict[str, Any]) -> None:
        self._clear_draw_offer_state()
        self._set_notice(format_error_message(msg.get("code"), msg.get("reason")), color="#F87171")

    def request_rematch(self) -> None:
        """Send ``CMD_REMATCH`` after GAME_OVER."""
        if (
            not self.game_over
            or self._rematch_offered_by_me
            or self._rematch_unavailable
            or not self.app.client.connected
        ):
            self._close_rematch_dialog()
            return
        try:
            self.app.client.send_command(
                CMD_REMATCH,
                on_ok=self._on_rematch_ok,
                on_err=self._on_rematch_err,
            )
        except ConnectionError as exc:
            self._close_rematch_dialog()
            self._set_notice(f"Lỗi yêu cầu đấu lại: {exc}", color="#F87171")

    def _on_rematch_ok(self, _msg: dict[str, Any]) -> None:
        self._close_rematch_dialog()
        if not self.game_over:
            return
        self._rematch_offered_by_me = True
        status_text = (
            f"Đã gửi lời mời đấu lại tới {self.opponent_username}. Đang chờ phản hồi..."
        )
        self._set_notice(status_text, color="#93C5FD")
        self._refresh_controls_state()
        if self._game_over_dialog is not None:
            self._game_over_dialog.update_rematch_ui(
                status_text,
                status_color="#93C5FD",
                btn_text="Đang chờ...",
                btn_enabled=False,
            )

    def _on_rematch_err(self, msg: dict[str, Any]) -> None:
        self._close_rematch_dialog()
        code = msg.get("code")
        err_text = format_error_message(code, msg.get("reason"))
        if code in (ERR_PLAYER_NOT_FOUND, ERR_INVALID_STATE):
            self._rematch_unavailable = True
            self._rematch_offered_by_me = False
            self._rematch_offered_by_opp = False
            self._refresh_controls_state()
            if self._game_over_dialog is not None:
                self._game_over_dialog.update_rematch_ui(
                    err_text,
                    status_color="#F87171",
                    btn_text="Đấu lại",
                    btn_enabled=False,
                )
        self._set_notice(err_text, color="#F87171")

    def decline_rematch(self) -> None:
        """Send ``CMD_REMATCH_DECLINE`` to reject an incoming rematch offer."""
        if (
            not self.game_over
            or self._rematch_unavailable
            or not self.app.client.connected
        ):
            self._close_rematch_dialog()
            return
        try:
            self.app.client.send_command(
                CMD_REMATCH_DECLINE,
                on_ok=self._on_rematch_decline_ok,
                on_err=self._on_rematch_decline_err,
            )
        except ConnectionError as exc:
            self._close_rematch_dialog()
            self._set_notice(f"Lỗi từ chối đấu lại: {exc}", color="#F87171")

    def _finalize_rematch_decline(self, status_text: str, *, color: str) -> None:
        self._close_rematch_dialog()
        self._rematch_unavailable = True
        self._rematch_offered_by_opp = False
        self._rematch_offered_by_me = False
        self._refresh_controls_state()
        if self._game_over_dialog is not None:
            self._game_over_dialog.update_rematch_ui(
                status_text,
                status_color=color,
                btn_text="Đấu lại",
                btn_enabled=False,
            )
        self._set_notice(status_text, color=color)

    def _on_rematch_decline_ok(self, _msg: dict[str, Any]) -> None:
        self._finalize_rematch_decline("Đã từ chối lời mời đấu lại.", color="#93C5FD")

    def _on_rematch_decline_err(self, msg: dict[str, Any]) -> None:
        err_text = format_error_message(msg.get("code"), msg.get("reason"))
        self._finalize_rematch_decline(err_text, color="#F87171")

    def request_replay(self) -> None:
        """Open ReplayFrame for the finished game."""
        if not self.game_over or self.game_id <= 0 or not hasattr(self.app, "open_replay"):
            return
        if self._game_over_dialog is not None:
            self._game_over_dialog.close_safely()
        self.app.open_replay(
            self.game_id,
            return_to="board",
            on_err=lambda m: self._set_notice(
                format_error_message(m.get("code"), m.get("reason")), color="#F87171"
            ),
        )

    def on_server_event(self, msg: dict[str, Any]) -> None:
        """Handle in-game and post-game server push events routed from ``ConnectFourApp``."""
        evt = msg.get("type")
        if evt == EVT_OPP_MOVE:
            self._handle_opp_move(msg)
        elif evt == EVT_GAME_OVER:
            self._handle_game_over(msg)
        elif evt == EVT_DRAW_OFFERED:
            self._handle_draw_offered()
        elif evt == EVT_DRAW_DECLINED:
            self._draw_offered_by_me = False
            self._refresh_controls_state()
            self._set_notice(f"{self.opponent_username} đã từ chối xin hòa.", color="#FBBF24")
        elif evt == EVT_PAUSE_OFFERED:
            self._show_pause_offer()
        elif evt == EVT_PAUSED:
            self._handle_paused()
        elif evt == EVT_RESUMED:
            self._handle_resumed()
        elif evt == EVT_PAUSE_DECLINED:
            self._pause_offered_by_me = False
            self._pause_request_in_flight = False
            self._refresh_controls_state()
            self._set_notice("Đối thủ đã từ chối tạm dừng.", color="#FBBF24")
        elif evt == EVT_REMATCH_OFFERED:
            self._handle_rematch_offered()
        elif evt == EVT_REMATCH_DECLINED:
            self._handle_rematch_declined(msg)
        elif evt == EVT_GAME_START:
            if hasattr(self.app, "on_game_start"):
                self.app.on_game_start(msg)

    def _handle_draw_offered(self) -> None:
        if self.game_over:
            return
        if self._draw_dialog is not None:
            self._draw_dialog.close_safely()
        self._draw_dialog = DrawOfferDialog(
            self,
            opponent=self.opponent_username,
            on_accept=self._send_draw_accept,
            on_decline=self._send_draw_decline,
            on_close=self._clear_draw_dialog,
        )

    def _clear_draw_dialog(self) -> None:
        self._draw_dialog = None

    def _handle_rematch_offered(self) -> None:
        if not self.game_over:
            return
        self._rematch_offered_by_opp = True
        status_text = f"{self.opponent_username} muốn đấu lại với bạn!"
        self._set_notice(status_text, color="#34D399")
        self._refresh_controls_state()
        if (
            self._game_over_dialog is not None
            and not self._game_over_dialog._closed
            and self._game_over_dialog.winfo_exists()
        ):
            self._game_over_dialog.update_rematch_ui(
                status_text,
                status_color="#34D399",
                btn_text="Chấp nhận đấu lại",
                btn_enabled=True,
            )
            return
        self._close_rematch_dialog()
        self._rematch_dialog = RematchOfferDialog(
            self,
            opponent=self.opponent_username,
            on_accept=self.request_rematch,
            on_decline=self.decline_rematch,
            on_close=self._clear_rematch_dialog,
        )

    def _handle_rematch_declined(self, msg: dict[str, Any]) -> None:
        if not self.game_over:
            return
        self._close_rematch_dialog()
        user = str(msg.get("user") or self.opponent_username)
        self._rematch_unavailable = True
        self._rematch_offered_by_me = False
        self._rematch_offered_by_opp = False
        status_text = f"{user} đã từ chối đấu lại hoặc rời sảnh."
        self._set_notice(status_text, color="#FBBF24")
        self._refresh_controls_state()
        if self._game_over_dialog is not None:
            self._game_over_dialog.update_rematch_ui(
                status_text,
                status_color="#FBBF24",
                btn_text="Đấu lại",
                btn_enabled=False,
            )

    def _handle_opp_move(self, msg: dict[str, Any]) -> None:
        col = msg.get("col")
        row = msg.get("row")
        if not isinstance(col, int) or not isinstance(row, int):
            return
        self._clear_draw_offer_state()
        self._cancel_pause_offer()
        self._apply_piece(col, row, self.opp_color, animate=True)
        if not self.game_over:
            self.current_turn = self.my_color
            self._set_notice("Đến lượt bạn!", color="#34D399")
            self._update_header()
            self._start_turn_timer()

    def _handle_game_over(self, msg: dict[str, Any]) -> None:
        self.game_over = True
        self._clear_pause_ui()
        self._move_in_flight = False
        self._draw_offered_by_me = False
        if self._draw_dialog is not None:
            self._draw_dialog.close_safely()
            self._draw_dialog = None
        self._stop_turn_timer()
        self._cancel_animation(commit=True)

        result = str(msg.get("result", RESULT_DRAW))
        reason = str(msg.get("reason", ""))
        elo_delta = int(msg.get("elo_delta", 0))
        new_elo = int(msg.get("new_elo", self.my_elo))
        game_id = msg.get("game_id", self.game_id)

        self.my_elo = new_elo
        if hasattr(self.app, "on_game_over_elo_update"):
            self.app.on_game_over_elo_update(new_elo)

        if reason == REASON_CONNECT4:
            if result == RESULT_WIN:
                self.winning_cells = set(find_winning_cells(self.grid_state, self.my_color))
            elif result == RESULT_LOSS:
                self.winning_cells = set(find_winning_cells(self.grid_state, self.opp_color))

        self._refresh_controls_state()

        summary_title, summary_color = _RESULT_STYLE.get(result, ("KẾT THÚC", "#93C5FD"))
        self._set_notice(
            f"{summary_title} ({format_game_over_reason(reason)}) — "
            f"ELO: {format_elo_delta(elo_delta)} → {new_elo}",
            color=summary_color,
        )
        self._update_header()
        self._draw_board()

        if self._game_over_dialog is not None:
            self._game_over_dialog.close_safely()
        self._game_over_dialog = GameOverDialog(
            self,
            game_id=game_id,
            result=result,
            reason=reason,
            elo_delta=elo_delta,
            new_elo=new_elo,
            on_rematch=self.request_rematch,
            on_replay=self.request_replay,
            on_return_lobby=self._handle_return_lobby,
            on_close=self._clear_game_over_dialog,
        )

    def _clear_game_over_dialog(self) -> None:
        self._game_over_dialog = None

    def _handle_return_lobby(self) -> None:
        if (
            self.game_over
            and self._rematch_offered_by_opp
            and not self._rematch_unavailable
            and self.app.client.connected
        ):
            self._rematch_unavailable = True
            try:
                self.app.client.send_command(CMD_REMATCH_DECLINE)
            except ConnectionError:
                pass
        if hasattr(self.app, "return_to_lobby"):
            self.app.return_to_lobby()
