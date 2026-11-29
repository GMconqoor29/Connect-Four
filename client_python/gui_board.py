"""6x7 Connect Four game board screen and Game Over dialog (M3 core)."""

from __future__ import annotations

import tkinter as tk
from typing import Any, Callable

import customtkinter as ctk

from protocol_const import (
    BOARD_COLS,
    BOARD_ROWS,
    CELL_EMPTY,
    CELL_RED,
    CELL_YELLOW,
    CMD_MOVE,
    CMD_SYNC,
    COLOR_RED,
    COLOR_YELLOW,
    CONNECT_TARGET,
    DEFAULT_TURN_TIME_SEC,
    EVT_GAME_OVER,
    EVT_OPP_MOVE,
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
    opposite_color,
)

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
        on_return_lobby: Callable[[], None],
        on_close: Callable[[], None],
    ) -> None:
        super().__init__(master)
        self._on_return_lobby = on_return_lobby
        self._on_close_cb = on_close
        self._closed = False

        self.title(f"Kết quả ván #{game_id}")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        _center_toplevel(self, master, 400, 270)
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
            wraplength=340,
            justify="center",
        ).grid(row=1, column=0, padx=20, pady=(0, 12))

        delta_str = format_elo_delta(elo_delta)
        elo_color = "#34D399" if elo_delta > 0 else ("#F87171" if elo_delta < 0 else "#93C5FD")
        elo_box = ctk.CTkFrame(card, corner_radius=10)
        elo_box.grid(row=2, column=0, padx=24, pady=(0, 16), sticky="ew")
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

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=3, column=0, padx=20, pady=(0, 16), sticky="ew")
        btn_row.grid_columnconfigure((0, 1), weight=1)

        self.inspect_btn = ctk.CTkButton(
            btn_row,
            text="Xem lại bàn cờ",
            fg_color=("gray70", "gray30"),
            hover_color=("gray60", "gray40"),
            command=self.close_safely,
        )
        self.inspect_btn.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        self.lobby_btn = ctk.CTkButton(
            btn_row,
            text="Về sảnh",
            font=ctk.CTkFont(weight="bold"),
            command=self._handle_return_lobby,
        )
        self.lobby_btn.grid(row=0, column=1, padx=(6, 0), sticky="ew")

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
        self.game_over: bool = False

        self.grid_state: list[list[str]] = [
            ["" for _ in range(BOARD_COLS)] for _ in range(BOARD_ROWS)
        ]
        self.last_move: tuple[int, int] | None = None
        self.winning_cells: set[tuple[int, int]] = set()
        self._hover_col: int | None = None
        self._move_in_flight: bool = False

        self._timer_id: str | None = None
        self._anim_id: str | None = None
        self._anim_state: dict[str, Any] | None = None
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
            width=140,
            command=self.request_sync,
        )
        self.sync_btn.pack(side="left", padx=(0, 8))

        self.return_lobby_btn = ctk.CTkButton(
            self.controls_frame,
            text="Về sảnh",
            width=120,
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

        self.grid_state = [["" for _ in range(BOARD_COLS)] for _ in range(BOARD_ROWS)]
        self.last_move = None
        self.winning_cells = set()
        self._hover_col = None
        self._move_in_flight = False

        self.sync_btn.configure(state="normal")
        self.return_lobby_btn.configure(state="disabled")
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
        """Cancel active timers/animations and close any open GameOverDialog."""
        self._stop_turn_timer()
        self._cancel_animation(commit=False)
        if self._game_over_dialog is not None:
            self._game_over_dialog.close_safely()
            self._game_over_dialog = None
        self._move_in_flight = False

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
        if self.turn_time <= 0 or self.game_over:
            self._render_timer_label()
            return
        self.remaining_sec = self.turn_time
        self._render_timer_label()
        self._timer_id = self.after(1000, self._tick_turn_timer)

    def _tick_turn_timer(self) -> None:
        self._timer_id = None
        if self.game_over or self.turn_time <= 0 or not self.winfo_exists():
            return
        if self.remaining_sec > 0:
            self.remaining_sec -= 1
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

    def _on_move_ok(self, msg: dict[str, Any]) -> None:
        self._move_in_flight = False
        col = msg.get("col")
        row = msg.get("row")
        if not isinstance(col, int) or not isinstance(row, int):
            return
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

    def on_server_event(self, msg: dict[str, Any]) -> None:
        """Handle in-game server push events routed from ``ConnectFourApp``."""
        evt = msg.get("type")
        if evt == EVT_OPP_MOVE:
            self._handle_opp_move(msg)
        elif evt == EVT_GAME_OVER:
            self._handle_game_over(msg)

    def _handle_opp_move(self, msg: dict[str, Any]) -> None:
        col = msg.get("col")
        row = msg.get("row")
        if not isinstance(col, int) or not isinstance(row, int):
            return
        self._apply_piece(col, row, self.opp_color, animate=True)
        if not self.game_over:
            self.current_turn = self.my_color
            self._set_notice("Đến lượt bạn!", color="#34D399")
            self._update_header()
            self._start_turn_timer()

    def _handle_game_over(self, msg: dict[str, Any]) -> None:
        self.game_over = True
        self._move_in_flight = False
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

        self.sync_btn.configure(state="disabled")
        self.return_lobby_btn.configure(state="normal")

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
            on_return_lobby=self._handle_return_lobby,
            on_close=self._clear_game_over_dialog,
        )

    def _clear_game_over_dialog(self) -> None:
        self._game_over_dialog = None

    def _handle_return_lobby(self) -> None:
        if hasattr(self.app, "return_to_lobby"):
            self.app.return_to_lobby()
