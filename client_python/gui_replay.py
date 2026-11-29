"""Match replay screen (GET_GAME) for Connect Four Online (M4 / C-08)."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import customtkinter as ctk

from gui_board import find_winning_cells, server_row_to_canvas_row
from protocol_const import (
    BOARD_COLS,
    BOARD_ROWS,
    COLOR_DRAW,
    COLOR_RED,
    COLOR_YELLOW,
)


def build_board_at_step(
    moves: list[int],
    step: int,
) -> tuple[list[list[str]], tuple[int, int] | None]:
    """Replay ``moves[:step]`` into a 6x7 grid and return ``(grid, last_move)``."""
    if not isinstance(moves, list):
        raise ValueError("moves must be a list of column indices")

    clamped = max(0, min(step, len(moves)))
    grid: list[list[str]] = [["" for _ in range(BOARD_COLS)] for _ in range(BOARD_ROWS)]
    last_move: tuple[int, int] | None = None

    for idx in range(clamped):
        col = moves[idx]
        if not isinstance(col, int) or isinstance(col, bool) or not (0 <= col < BOARD_COLS):
            raise ValueError(f"Invalid move column at index {idx}: {col!r}")
        color = COLOR_RED if idx % 2 == 0 else COLOR_YELLOW
        placed_row = -1
        for r in range(BOARD_ROWS):
            if grid[r][col] == "":
                grid[r][col] = color
                placed_row = r
                break
        if placed_row == -1:
            raise ValueError(f"Column {col} overflowed at move index {idx}")
        last_move = (placed_row, col)

    return grid, last_move


def validate_game_payload(msg: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a ``GET_GAME`` OK payload."""
    if not isinstance(msg, dict):
        raise ValueError("GET_GAME payload must be a dict")
    game_id = msg.get("game_id")
    red = msg.get("red")
    yellow = msg.get("yellow")
    winner = msg.get("winner")
    moves = msg.get("moves")

    if not isinstance(game_id, int) or isinstance(game_id, bool) or game_id <= 0:
        raise ValueError("Invalid game_id")
    if not isinstance(red, str) or not red:
        raise ValueError("Invalid red player name")
    if not isinstance(yellow, str) or not yellow:
        raise ValueError("Invalid yellow player name")
    if winner not in (COLOR_RED, COLOR_YELLOW, COLOR_DRAW):
        raise ValueError(f"Invalid winner: {winner!r}")
    if not isinstance(moves, list):
        raise ValueError("moves must be a list")

    # Validate full move sequence up front
    build_board_at_step(moves, len(moves))
    return {
        "game_id": game_id,
        "red": red,
        "yellow": yellow,
        "winner": winner,
        "moves": list(moves),
    }


class ReplayFrame(ctk.CTkFrame):
    """Read-only 6x7 replay viewer with step navigation and 600ms autoplay."""

    CELL_SIZE = 70
    CELL_PAD = 8
    BOARD_BG = "#1D4ED8"
    CANVAS_BG = "#0F172A"
    EMPTY_SLOT_COLOR = "#0B1120"
    AUTOPLAY_INTERVAL_MS = 600

    _DISC_COLORS: dict[str, tuple[str, str]] = {
        COLOR_RED: ("#EF4444", "#FCA5A5"),
        COLOR_YELLOW: ("#FACC15", "#FEF08A"),
    }

    def __init__(self, master: ctk.CTkBaseClass, app: Any) -> None:
        super().__init__(master, fg_color="transparent")
        self.app = app

        self.game_id: int = 0
        self.red_player: str = ""
        self.yellow_player: str = ""
        self.winner: str = COLOR_DRAW
        self.moves: list[int] = []
        self.current_step: int = 0
        self._return_to: str = "lobby"

        self._playing: bool = False
        self._play_after_id: str | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_ui()

    def _build_ui(self) -> None:
        # 1) Header
        header = ctk.CTkFrame(self, corner_radius=12)
        header.grid(row=0, column=0, padx=16, pady=(14, 8), sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        self.title_label = ctk.CTkLabel(
            header,
            text="Xem lại ván đấu",
            font=ctk.CTkFont(size=18, weight="bold"),
        )
        self.title_label.grid(row=0, column=0, padx=16, pady=(12, 2), sticky="w")

        self.subtitle_label = ctk.CTkLabel(
            header,
            text="Nước đi: 0 / 0",
            font=ctk.CTkFont(size=13),
            text_color="#93C5FD",
        )
        self.subtitle_label.grid(row=1, column=0, padx=16, pady=(0, 12), sticky="w")

        # 2) Read-only Canvas 6x7
        board_container = ctk.CTkFrame(self, corner_radius=12)
        board_container.grid(row=1, column=0, padx=16, pady=4, sticky="nsew")
        board_container.grid_columnconfigure(0, weight=1)
        board_container.grid_rowconfigure(0, weight=1)

        self.canvas = tk.Canvas(
            board_container,
            width=BOARD_COLS * self.CELL_SIZE,
            height=BOARD_ROWS * self.CELL_SIZE,
            bg=self.CANVAS_BG,
            highlightthickness=0,
        )
        self.canvas.grid(row=0, column=0, padx=12, pady=12)

        # 3) Playback controls bar
        footer = ctk.CTkFrame(self, corner_radius=12)
        footer.grid(row=2, column=0, padx=16, pady=(6, 14), sticky="ew")
        footer.grid_columnconfigure(0, weight=1)

        controls = ctk.CTkFrame(footer, fg_color="transparent")
        controls.grid(row=0, column=0, padx=14, pady=12)

        self.first_btn = ctk.CTkButton(
            controls, text="|< Đầu", width=86, command=self.step_first
        )
        self.first_btn.pack(side="left", padx=4)

        self.prev_btn = ctk.CTkButton(
            controls, text="< Lùi", width=86, command=self.step_prev
        )
        self.prev_btn.pack(side="left", padx=4)

        self.play_btn = ctk.CTkButton(
            controls,
            text="▶ Phát",
            width=116,
            fg_color="#059669",
            hover_color="#047857",
            font=ctk.CTkFont(weight="bold"),
            command=self.toggle_play,
        )
        self.play_btn.pack(side="left", padx=6)

        self.next_btn = ctk.CTkButton(
            controls, text="Tiến >", width=86, command=self.step_next
        )
        self.next_btn.pack(side="left", padx=4)

        self.last_btn = ctk.CTkButton(
            controls, text="Cuối >|", width=86, command=self.step_last
        )
        self.last_btn.pack(side="left", padx=4)

        self.close_btn = ctk.CTkButton(
            controls,
            text="Đóng",
            width=96,
            fg_color="#374151",
            hover_color="#4B5563",
            command=self._handle_close,
        )
        self.close_btn.pack(side="left", padx=(16, 4))

    def load_game(self, msg: dict[str, Any], *, return_to: str = "lobby") -> None:
        """Load validated ``GET_GAME`` data and render initial step 0."""
        self.cleanup()
        data = validate_game_payload(msg)
        self.game_id = data["game_id"]
        self.red_player = data["red"]
        self.yellow_player = data["yellow"]
        self.winner = data["winner"]
        self.moves = data["moves"]
        self.current_step = 0
        self._return_to = return_to

        if self.winner == COLOR_RED:
            winner_vi = f"{self.red_player} (Đỏ) thắng"
        elif self.winner == COLOR_YELLOW:
            winner_vi = f"{self.yellow_player} (Vàng) thắng"
        else:
            winner_vi = "Hòa"

        self.title_label.configure(
            text=(
                f"Ván #{self.game_id}: RED ({self.red_player}) vs "
                f"YELLOW ({self.yellow_player}) — Kết quả: {winner_vi}"
            )
        )
        self._render()

    def cleanup(self) -> None:
        """Stop autoplay timer cleanly."""
        self._stop_autoplay()

    def _stop_autoplay(self) -> None:
        self._playing = False
        if self._play_after_id is not None:
            try:
                self.after_cancel(self._play_after_id)
            except Exception:
                pass
            self._play_after_id = None
        if hasattr(self, "play_btn"):
            self.play_btn.configure(text="▶ Phát")

    def step_first(self) -> None:
        self._stop_autoplay()
        self.current_step = 0
        self._render()

    def step_prev(self) -> None:
        self._stop_autoplay()
        if self.current_step > 0:
            self.current_step -= 1
        self._render()

    def step_next(self) -> None:
        self._stop_autoplay()
        if self.current_step < len(self.moves):
            self.current_step += 1
        self._render()

    def step_last(self) -> None:
        self._stop_autoplay()
        self.current_step = len(self.moves)
        self._render()

    def toggle_play(self) -> None:
        if self._playing:
            self._stop_autoplay()
            return
        if not self.moves:
            return
        if self.current_step >= len(self.moves):
            self.current_step = 0
            self._render()
        self._playing = True
        self.play_btn.configure(text="⏸ Tạm dừng")
        self._play_after_id = self.after(self.AUTOPLAY_INTERVAL_MS, self._autoplay_tick)

    def _autoplay_tick(self) -> None:
        self._play_after_id = None
        if not self._playing or not self.winfo_exists():
            return
        if self.current_step < len(self.moves):
            self.current_step += 1
            self._render()
        if self.current_step >= len(self.moves):
            self._stop_autoplay()
            return
        self._play_after_id = self.after(self.AUTOPLAY_INTERVAL_MS, self._autoplay_tick)

    def _render(self) -> None:
        grid, last_move = build_board_at_step(self.moves, self.current_step)
        total = len(self.moves)

        if self.current_step == 0:
            detail = "Bàn cờ ban đầu"
        else:
            last_idx = self.current_step - 1
            color_vi = "RED" if last_idx % 2 == 0 else "YELLOW"
            detail = f"{color_vi} thả cột {self.moves[last_idx]}"
        self.subtitle_label.configure(
            text=f"Nước {self.current_step} / {total} — {detail}"
        )

        winning_cells: set[tuple[int, int]] = set()
        if self.current_step == total and self.winner in (COLOR_RED, COLOR_YELLOW):
            winning_cells = set(find_winning_cells(grid, self.winner))

        self.canvas.delete("all")
        total_w = BOARD_COLS * self.CELL_SIZE
        total_h = BOARD_ROWS * self.CELL_SIZE
        self.canvas.create_rectangle(0, 0, total_w, total_h, fill=self.BOARD_BG, outline="")

        for server_row in range(BOARD_ROWS):
            canvas_row = server_row_to_canvas_row(server_row)
            y0 = canvas_row * self.CELL_SIZE + self.CELL_PAD
            y1 = (canvas_row + 1) * self.CELL_SIZE - self.CELL_PAD
            for col in range(BOARD_COLS):
                x0 = col * self.CELL_SIZE + self.CELL_PAD
                x1 = (col + 1) * self.CELL_SIZE - self.CELL_PAD
                cell = grid[server_row][col]
                if cell in self._DISC_COLORS:
                    fill, outline = self._DISC_COLORS[cell]
                    width = 2
                else:
                    fill = self.EMPTY_SLOT_COLOR
                    outline = "#1E293B"
                    width = 1

                if (server_row, col) in winning_cells:
                    outline = "#FFFFFF"
                    width = 4
                elif last_move == (server_row, col):
                    outline = "#E2E8F0"
                    width = 3

                self.canvas.create_oval(
                    x0, y0, x1, y1, fill=fill, outline=outline, width=width
                )

    def _handle_close(self) -> None:
        self.cleanup()
        if hasattr(self.app, "close_replay"):
            self.app.close_replay(self._return_to)
