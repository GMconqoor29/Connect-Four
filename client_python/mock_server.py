"""Stateful NDJSON v2.1 TCP mock server for developing and testing client_python."""

from __future__ import annotations

import argparse
import json
import math
import random
import socket
import socketserver
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from protocol_const import (
    BOARD_COLS,
    BOARD_ROWS,
    BOT_DIFFICULTY_EASY,
    BOT_DIFFICULTY_HARD,
    BOT_DIFFICULTY_MEDIUM,
    BOT_EASY_ELO,
    BOT_HARD_ELO,
    BOT_MEDIUM_ELO,
    BOT_USER_EASY,
    BOT_USER_HARD,
    BOT_USER_MEDIUM,
    BOT_USERS,
    BOT_ELOS,
    CELL_EMPTY,
    CELL_RED,
    CELL_YELLOW,
    CHALLENGE_TIMEOUT_SEC,
    CMD_ACCEPT,
    CMD_CHALLENGE,
    CMD_CHANGEPASS,
    CMD_CREATE_ROOM,
    CMD_DECLINE,
    CMD_DRAW_ACCEPT,
    CMD_DRAW_DECLINE,
    CMD_DRAW_OFFER,
    CMD_GET_GAME,
    CMD_HISTORY,
    CMD_JOIN_ROOM,
    CMD_LEAVE_ROOM,
    CMD_LIST_PLAYERS,
    CMD_LIST_ROOMS,
    CMD_LOGIN,
    CMD_LOGOUT,
    CMD_MOVE,
    CMD_PING,
    CMD_PLAY_BOT,
    CMD_PROFILE,
    CMD_REGISTER,
    CMD_REMATCH,
    CMD_REMATCH_DECLINE,
    CMD_RESIGN,
    CMD_SYNC,
    COLOR_DRAW,
    COLOR_RED,
    COLOR_YELLOW,
    DEFAULT_ELO,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_TURN_TIME_SEC,
    ELO_K_FACTOR,
    ERR_ALREADY_LOGGED_IN,
    ERR_BAD_ARGUMENTS,
    ERR_BAD_CREDENTIALS,
    ERR_CANNOT_CHALLENGE_SELF,
    ERR_COLUMN_FULL,
    ERR_GAME_NOT_FOUND,
    ERR_INVALID_COLUMN,
    ERR_INVALID_STATE,
    ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT,
    ERR_LINE_TOO_LONG,
    ERR_MALFORMED_JSON,
    ERR_NO_PENDING_OFFER,
    ERR_NO_SUCH_CHALLENGE,
    ERR_NOT_YOUR_TURN,
    ERR_PLAYER_BUSY,
    ERR_PLAYER_NOT_FOUND,
    ERR_ROOM_FULL,
    ERR_ROOM_NOT_FOUND,
    ERR_UNKNOWN_COMMAND,
    ERR_USERNAME_TAKEN,
    ERR_WRONG_OLD_PASSWORD,
    ERROR_REASONS,
    EVT_CHALLENGE_DECLINED,
    EVT_CHALLENGE_EXPIRED,
    EVT_CHALLENGED,
    EVT_DRAW_DECLINED,
    EVT_DRAW_OFFERED,
    EVT_GAME_OVER,
    EVT_GAME_START,
    EVT_OPP_MOVE,
    EVT_REMATCH_DECLINED,
    EVT_REMATCH_OFFERED,
    EVT_ROOM_JOINED,
    EVT_STATUS_CHANGE,
    HISTORY_DEFAULT_LIMIT,
    HISTORY_MAX_LIMIT,
    HISTORY_MODE_BOT,
    HISTORY_MODE_PVP,
    MAX_LINE_BYTES,
    MAX_LIST_PLAYERS_LIMIT,
    MAX_LIST_ROOMS_LIMIT,
    MSG_TYPE_ERR,
    MSG_TYPE_OK,
    REASON_BOARD_FULL,
    REASON_CONNECT4,
    REASON_DISCONNECT,
    REASON_DRAW_AGREED,
    REASON_RESIGN,
    REASON_TIMEOUT,
    RESULT_DRAW,
    RESULT_LOSS,
    RESULT_WIN,
    ROOM_STATUS_PLAYING,
    ROOM_STATUS_WAITING,
    STATUS_IDLE,
    STATUS_IN_GAME,
    STATUS_IN_ROOM,
    STATUS_OFFLINE,
    TIMEOUT_SEC,
    TOTAL_CELLS,
    has_bot_prefix,
    is_bot_user,
    is_known_command,
    is_valid_password,
    is_valid_turn_time,
    is_valid_username,
    opposite_color,
)

_STATUS_PRIORITY = {
    STATUS_IDLE: 0,
    STATUS_IN_ROOM: 1,
    STATUS_IN_GAME: 2,
}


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


@dataclass
class MockRoom:
    """In-memory lobby room."""

    room_id: int
    host: str
    guest: str | None = None
    status: str = ROOM_STATUS_WAITING
    turn_time: int = DEFAULT_TURN_TIME_SEC

    @property
    def player_count(self) -> int:
        return 2 if self.guest is not None else 1


@dataclass
class MockChallenge:
    """Pending 1-on-1 challenge from ``challenger`` to ``target``."""

    challenger: str
    target: str
    turn_time: int
    created_at: float


@dataclass
class MockMatch:
    """In-memory active PvP match state for M3 testing."""

    game_id: int
    red: str
    yellow: str
    room_id: int | None
    turn_time: int
    grid: list[list[str]] = field(
        default_factory=lambda: [["" for _ in range(BOARD_COLS)] for _ in range(BOARD_ROWS)]
    )
    current_turn: str = COLOR_RED
    turn_start: float = 0.0
    moves: list[int] = field(default_factory=list)
    draw_offer_by: str | None = None
    finished: bool = False
    is_bot_match: bool = False
    bot_difficulty: str | None = None


@dataclass
class MockFinishedGame:
    """Persisted finished game record for HISTORY and GET_GAME."""

    game_id: int
    red: str
    yellow: str
    winner: str
    reason: str
    red_elo_delta: int
    yellow_elo_delta: int
    is_bot_match: bool
    moves: list[int]
    ended_at: int


@dataclass
class MockRematchState:
    """Post-game rematch eligibility and pending offer state."""

    last_opponent: str
    last_color: str
    last_turn_time: int
    available: bool = True
    offered: bool = False


def _check_win(grid: list[list[str]], row: int, col: int, color: str) -> bool:
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        count = 1
        for sign in (1, -1):
            nr, nc = row + sign * dr, col + sign * dc
            while (
                0 <= nr < BOARD_ROWS
                and 0 <= nc < BOARD_COLS
                and grid[nr][nc] == color
            ):
                count += 1
                nr += sign * dr
                nc += sign * dc
        if count >= 4:
            return True
    return False


def _board_to_sync_strings(grid: list[list[str]]) -> list[str]:
    rows: list[str] = []
    for server_row in range(BOARD_ROWS - 1, -1, -1):
        chars = []
        for col in range(BOARD_COLS):
            cell = grid[server_row][col]
            if cell == COLOR_RED:
                chars.append(CELL_RED)
            elif cell == COLOR_YELLOW:
                chars.append(CELL_YELLOW)
            else:
                chars.append(CELL_EMPTY)
        rows.append("".join(chars))
    return rows


def _compute_pvp_elo(
    red_elo: int, yellow_elo: int, winner_color: str | None
) -> tuple[int, int]:
    expected_red = 1.0 / (1.0 + 10.0 ** ((yellow_elo - red_elo) / 400.0))
    expected_yellow = 1.0 / (1.0 + 10.0 ** ((red_elo - yellow_elo) / 400.0))
    if winner_color == COLOR_RED:
        s_red, s_yellow = 1.0, 0.0
    elif winner_color == COLOR_YELLOW:
        s_red, s_yellow = 0.0, 1.0
    else:
        s_red, s_yellow = 0.5, 0.5
    return (
        int(round(ELO_K_FACTOR * (s_red - expected_red))),
        int(round(ELO_K_FACTOR * (s_yellow - expected_yellow))),
    )


def _compute_bot_elo_delta(player_elo: int, bot_elo: int, result: str) -> int:
    """Match elo_compute_bot in the C server (C11 lround for positive values)."""
    score = {RESULT_WIN: 1.0, RESULT_DRAW: 0.5, RESULT_LOSS: 0.0}[result]
    expected = 1.0 / (1.0 + 10.0 ** ((bot_elo - player_elo) / 400.0))
    return max(0, math.floor(ELO_K_FACTOR * (score - expected) + 0.5))


_BOT_COL_ORDER: tuple[int, ...] = (3, 2, 4, 1, 5, 0, 6)
_BOT_DIFFICULTY_BY_USER: dict[str, str] = {
    BOT_USER_EASY: BOT_DIFFICULTY_EASY,
    BOT_USER_MEDIUM: BOT_DIFFICULTY_MEDIUM,
    BOT_USER_HARD: BOT_DIFFICULTY_HARD,
}


def _drop_piece(grid: list[list[str]], col: int, color: str) -> int:
    """Drop ``color`` into ``col``; return landing row or -1 if full."""
    for r in range(BOARD_ROWS):
        if grid[r][col] == "":
            grid[r][col] = color
            return r
    return -1


def _valid_bot_cols(grid: list[list[str]]) -> list[int]:
    return [c for c in _BOT_COL_ORDER if grid[BOARD_ROWS - 1][c] == ""]


def _find_immediate_win(grid: list[list[str]], color: str) -> int | None:
    for col in _valid_bot_cols(grid):
        row = _drop_piece(grid, col, color)
        won = _check_win(grid, row, col, color)
        grid[row][col] = ""
        if won:
            return col
    return None


def _score_window(window: list[str], bot_color: str, opp_color: str) -> int:
    bot_count = window.count(bot_color)
    opp_count = window.count(opp_color)
    empty_count = window.count("")
    if bot_count == 4:
        return 10000
    if opp_count == 4:
        return -10000
    if bot_count == 3 and empty_count == 1:
        return 12
    if bot_count == 2 and empty_count == 2:
        return 3
    if opp_count == 3 and empty_count == 1:
        return -15
    if opp_count == 2 and empty_count == 2:
        return -2
    return 0


def _evaluate_board(grid: list[list[str]], bot_color: str) -> int:
    opp_color = opposite_color(bot_color) or COLOR_RED
    score = sum(1 for r in range(BOARD_ROWS) if grid[r][3] == bot_color) * 3
    for r in range(BOARD_ROWS):
        for c in range(BOARD_COLS - 3):
            score += _score_window([grid[r][c + i] for i in range(4)], bot_color, opp_color)
    for c in range(BOARD_COLS):
        for r in range(BOARD_ROWS - 3):
            score += _score_window([grid[r + i][c] for i in range(4)], bot_color, opp_color)
    for r in range(BOARD_ROWS - 3):
        for c in range(BOARD_COLS - 3):
            score += _score_window([grid[r + i][c + i] for i in range(4)], bot_color, opp_color)
            score += _score_window([grid[r + 3 - i][c + i] for i in range(4)], bot_color, opp_color)
    return score


def _minimax(
    grid: list[list[str]],
    depth: int,
    alpha: int,
    beta: int,
    maximizing: bool,
    bot_color: str,
    opp_color: str,
) -> tuple[int | None, int]:
    valid_cols = _valid_bot_cols(grid)
    if not valid_cols:
        return None, 0
    if depth == 0:
        return None, _evaluate_board(grid, bot_color)

    win_col = _find_immediate_win(grid, bot_color if maximizing else opp_color)
    if win_col is not None:
        bonus = 100000 + depth
        return win_col, bonus if maximizing else -bonus

    best_col = valid_cols[0]
    if maximizing:
        value = -10**9
        for col in valid_cols:
            row = _drop_piece(grid, col, bot_color)
            _, new_score = _minimax(grid, depth - 1, alpha, beta, False, bot_color, opp_color)
            grid[row][col] = ""
            if new_score > value:
                value = new_score
                best_col = col
            alpha = max(alpha, value)
            if alpha >= beta:
                break
        return best_col, value

    value = 10**9
    for col in valid_cols:
        row = _drop_piece(grid, col, opp_color)
        _, new_score = _minimax(grid, depth - 1, alpha, beta, True, bot_color, opp_color)
        grid[row][col] = ""
        if new_score < value:
            value = new_score
            best_col = col
        beta = min(beta, value)
        if alpha >= beta:
            break
    return best_col, value


def _bot_choose_move(grid: list[list[str]], bot_color: str, difficulty: str) -> int:
    """Choose a valid column for Bot AI based on ``difficulty``."""
    valid_cols = _valid_bot_cols(grid)
    if not valid_cols:
        raise RuntimeError("No valid columns for bot move")

    win_col = _find_immediate_win(grid, bot_color)
    if win_col is not None:
        return win_col

    opp_color = opposite_color(bot_color) or COLOR_RED
    block_col = _find_immediate_win(grid, opp_color)
    if block_col is not None:
        return block_col

    if difficulty == BOT_DIFFICULTY_EASY:
        return random.choice(valid_cols)

    depth = 3 if difficulty == BOT_DIFFICULTY_MEDIUM else 5
    best_col, _ = _minimax(grid, depth, -10**9, 10**9, True, bot_color, opp_color)
    return best_col if best_col is not None else valid_cols[0]


class MockState:
    """Thread-safe shared state across connected mock client handlers."""

    def __init__(
        self,
        challenge_timeout: float = float(CHALLENGE_TIMEOUT_SEC),
        idle_timeout: float | None = float(TIMEOUT_SEC),
    ) -> None:
        self.lock = threading.Lock()
        self.challenge_timeout = challenge_timeout
        self.idle_timeout = idle_timeout
        self.users: dict[str, MockUser] = {
            "hieu": MockUser(username="hieu", password="123456"),
            "hao": MockUser(username="hao", password="123456"),
            BOT_USER_EASY: MockUser(
                username=BOT_USER_EASY, password=None, elo=BOT_EASY_ELO, is_bot=True
            ),
            BOT_USER_MEDIUM: MockUser(
                username=BOT_USER_MEDIUM, password=None, elo=BOT_MEDIUM_ELO, is_bot=True
            ),
            BOT_USER_HARD: MockUser(
                username=BOT_USER_HARD, password=None, elo=BOT_HARD_ELO, is_bot=True
            ),
        }
        self.active_sessions: dict[str, str] = {}
        self.handlers: dict[str, MockHandler] = {}
        self.rooms: dict[int, MockRoom] = {}
        self.user_room: dict[str, int] = {}
        self.next_room_id: int = 1
        self.next_game_id: int = 1
        self.outgoing_challenges: dict[str, MockChallenge] = {}
        self.matches: dict[int, MockMatch] = {}
        self.user_match: dict[str, int] = {}
        self.finished_games: dict[int, MockFinishedGame] = {}
        self.finished_order: list[int] = []
        self.rematch_states: dict[str, MockRematchState] = {}
        self.rematch_offline_peers: dict[str, str] = {}

    def build_status_broadcasts_locked(
        self,
        changed_user: str,
        status: str,
        *,
        exclude: set[str] | None = None,
    ) -> list[tuple[MockHandler, dict[str, Any]]]:
        """Collect STATUS_CHANGE events for IDLE and IN_ROOM sessions (must hold lock)."""
        payload = {"type": EVT_STATUS_CHANGE, "user": changed_user, "status": status}
        skipped = exclude if exclude is not None else {changed_user}
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        for uname, st in self.active_sessions.items():
            if uname in skipped or st not in (STATUS_IDLE, STATUS_IN_ROOM):
                continue
            handler = self.handlers.get(uname)
            if handler is not None:
                deliveries.append((handler, payload))
        return deliveries

    def cancel_challenges_involving_locked(
        self,
        username: str,
        *,
        notify_self: bool = False,
    ) -> list[tuple[MockHandler, dict[str, Any]]]:
        """Cancel all outgoing/incoming challenges for ``username`` (must hold lock)."""
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        to_delete: list[str] = []

        for challenger, ch in self.outgoing_challenges.items():
            if ch.challenger != username and ch.target != username:
                continue
            to_delete.append(challenger)
            peer = ch.target if ch.challenger == username else ch.challenger
            peer_handler = self.handlers.get(peer)
            if peer_handler is not None:
                deliveries.append(
                    (peer_handler, {"type": EVT_CHALLENGE_EXPIRED, "user": username})
                )
            if notify_self:
                self_handler = self.handlers.get(username)
                if self_handler is not None:
                    deliveries.append(
                        (self_handler, {"type": EVT_CHALLENGE_EXPIRED, "user": peer})
                    )

        for challenger in to_delete:
            self.outgoing_challenges.pop(challenger, None)

        return deliveries

    def sweep_expired_challenges_locked(
        self, now: float | None = None
    ) -> list[tuple[MockHandler, dict[str, Any]]]:
        """Expire challenges exceeding ``challenge_timeout`` (must hold lock)."""
        if now is None:
            now = time.monotonic()
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        expired: list[MockChallenge] = []
        for ch in list(self.outgoing_challenges.values()):
            if now - ch.created_at >= self.challenge_timeout:
                expired.append(ch)
                self.outgoing_challenges.pop(ch.challenger, None)

        for ch in expired:
            c_handler = self.handlers.get(ch.challenger)
            if c_handler is not None:
                deliveries.append(
                    (c_handler, {"type": EVT_CHALLENGE_EXPIRED, "user": ch.target})
                )
            t_handler = self.handlers.get(ch.target)
            if t_handler is not None:
                deliveries.append(
                    (t_handler, {"type": EVT_CHALLENGE_EXPIRED, "user": ch.challenger})
                )
        return deliveries

    def sweep_expired_challenges(self) -> None:
        """Sweep expired challenges and send notifications outside the lock."""
        with self.lock:
            deliveries = self.sweep_expired_challenges_locked()
        _dispatch_deliveries(deliveries)

    def create_pvp_match_locked(
        self,
        red_user: str,
        yellow_user: str,
        turn_time: int,
        *,
        room_id: int | None = None,
    ) -> tuple[MockMatch, list[tuple[MockHandler, dict[str, Any]]]]:
        """Create a PvP MockMatch, transition both players to IN_GAME, and queue GAME_START."""
        return self.create_match_locked(
            red_user, yellow_user, turn_time, room_id=room_id, is_bot_match=False
        )

    def create_match_locked(
        self,
        red_user: str,
        yellow_user: str,
        turn_time: int,
        *,
        room_id: int | None = None,
        is_bot_match: bool = False,
        bot_difficulty: str | None = None,
    ) -> tuple[MockMatch, list[tuple[MockHandler, dict[str, Any]]]]:
        """Create a PvP or Bot MockMatch, transition human player(s) to IN_GAME, and queue events."""
        game_id = self.next_game_id
        self.next_game_id += 1
        match = MockMatch(
            game_id=game_id,
            red=red_user,
            yellow=yellow_user,
            room_id=room_id,
            turn_time=turn_time,
            turn_start=time.monotonic(),
            is_bot_match=is_bot_match,
            bot_difficulty=bot_difficulty,
        )
        self.matches[game_id] = match
        human_players = [u for u in (red_user, yellow_user) if not is_bot_user(u)]
        for uname in human_players:
            self.user_match[uname] = game_id
            self.rematch_states.pop(uname, None)
            self.rematch_offline_peers.pop(uname, None)
            self.active_sessions[uname] = STATUS_IN_GAME

        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        red_handler = None if is_bot_user(red_user) else self.handlers.get(red_user)
        yellow_handler = None if is_bot_user(yellow_user) else self.handlers.get(yellow_user)

        if room_id is not None and red_handler is not None:
            deliveries.append((red_handler, {"type": EVT_ROOM_JOINED, "user": yellow_user}))

        if red_handler is not None:
            deliveries.append(
                (
                    red_handler,
                    {
                        "type": EVT_GAME_START,
                        "game_id": game_id,
                        "opponent": yellow_user,
                        "color": COLOR_RED,
                        "first": True,
                        "turn_time": turn_time,
                    },
                )
            )
        if yellow_handler is not None:
            deliveries.append(
                (
                    yellow_handler,
                    {
                        "type": EVT_GAME_START,
                        "game_id": game_id,
                        "opponent": red_user,
                        "color": COLOR_YELLOW,
                        "first": False,
                        "turn_time": turn_time,
                    },
                )
            )

        # If Bot holds RED (human goes second on rematch #28), play Bot's first move immediately.
        if is_bot_match and is_bot_user(red_user):
            diff = bot_difficulty or _BOT_DIFFICULTY_BY_USER.get(red_user, BOT_DIFFICULTY_MEDIUM)
            bot_col = _bot_choose_move(match.grid, COLOR_RED, diff)
            bot_row = _drop_piece(match.grid, bot_col, COLOR_RED)
            match.moves.append(bot_col)
            match.current_turn = COLOR_YELLOW
            match.turn_start = time.monotonic()
            if yellow_handler is not None:
                deliveries.append(
                    (yellow_handler, {"type": EVT_OPP_MOVE, "col": bot_col, "row": bot_row})
                )

        exclude = set(human_players)
        for uname in human_players:
            deliveries.extend(
                self.build_status_broadcasts_locked(uname, STATUS_IN_GAME, exclude=exclude)
            )
        return match, deliveries

    def finish_match_locked(
        self,
        match: MockMatch,
        winner_color: str | None,
        reason: str,
    ) -> list[tuple[MockHandler, dict[str, Any]]]:
        """Finalize a MockMatch, update ELO/stats, clean room, and queue GAME_OVER."""
        if match.finished:
            return []
        match.finished = True
        self.matches.pop(match.game_id, None)
        self.user_match.pop(match.red, None)
        self.user_match.pop(match.yellow, None)

        if match.room_id is not None:
            self.rooms.pop(match.room_id, None)
            self.user_room.pop(match.red, None)
            self.user_room.pop(match.yellow, None)

        if match.is_bot_match:
            return self._finish_bot_match_locked(match, winner_color, reason)

        red_record = self.users.get(match.red)
        yellow_record = self.users.get(match.yellow)
        red_elo = red_record.elo if red_record is not None else DEFAULT_ELO
        yellow_elo = yellow_record.elo if yellow_record is not None else DEFAULT_ELO
        red_delta, yellow_delta = _compute_pvp_elo(red_elo, yellow_elo, winner_color)

        if winner_color == COLOR_RED:
            red_res, yellow_res = RESULT_WIN, RESULT_LOSS
        elif winner_color == COLOR_YELLOW:
            red_res, yellow_res = RESULT_LOSS, RESULT_WIN
        else:
            red_res, yellow_res = RESULT_DRAW, RESULT_DRAW

        if red_record is not None:
            red_record.elo += red_delta
            if red_res == RESULT_WIN:
                red_record.wins += 1
            elif red_res == RESULT_LOSS:
                red_record.losses += 1
            else:
                red_record.draws += 1
            red_new_elo = red_record.elo
        else:
            red_new_elo = red_elo + red_delta

        if yellow_record is not None:
            yellow_record.elo += yellow_delta
            if yellow_res == RESULT_WIN:
                yellow_record.wins += 1
            elif yellow_res == RESULT_LOSS:
                yellow_record.losses += 1
            else:
                yellow_record.draws += 1
            yellow_new_elo = yellow_record.elo
        else:
            yellow_new_elo = yellow_elo + yellow_delta

        finished_record = MockFinishedGame(
            game_id=match.game_id,
            red=match.red,
            yellow=match.yellow,
            winner=winner_color or COLOR_DRAW,
            reason=reason,
            red_elo_delta=red_delta,
            yellow_elo_delta=yellow_delta,
            is_bot_match=False,
            moves=list(match.moves),
            ended_at=int(time.time()),
        )
        self.finished_games[match.game_id] = finished_record
        self.finished_order.append(match.game_id)

        both_online = (
            match.red in self.active_sessions and match.yellow in self.active_sessions
        )
        self.rematch_offline_peers.pop(match.red, None)
        self.rematch_offline_peers.pop(match.yellow, None)
        if both_online:
            self.rematch_states[match.red] = MockRematchState(
                last_opponent=match.yellow,
                last_color=COLOR_RED,
                last_turn_time=match.turn_time,
            )
            self.rematch_states[match.yellow] = MockRematchState(
                last_opponent=match.red,
                last_color=COLOR_YELLOW,
                last_turn_time=match.turn_time,
            )
        else:
            self.rematch_states.pop(match.red, None)
            self.rematch_states.pop(match.yellow, None)

        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        for uname, res, delta, new_elo in (
            (match.red, red_res, red_delta, red_new_elo),
            (match.yellow, yellow_res, yellow_delta, yellow_new_elo),
        ):
            if uname in self.active_sessions:
                self.active_sessions[uname] = STATUS_IDLE
                handler = self.handlers.get(uname)
                if handler is not None:
                    deliveries.append(
                        (
                            handler,
                            {
                                "type": EVT_GAME_OVER,
                                "game_id": match.game_id,
                                "result": res,
                                "reason": reason,
                                "elo_delta": delta,
                                "new_elo": new_elo,
                            },
                        )
                    )
                deliveries.extend(self.build_status_broadcasts_locked(uname, STATUS_IDLE))
        return deliveries

    def _finish_bot_match_locked(
        self,
        match: MockMatch,
        winner_color: str | None,
        reason: str,
    ) -> list[tuple[MockHandler, dict[str, Any]]]:
        """Finalize a Bot match using protected ELO scoring (Way A)."""
        human_is_red = not is_bot_user(match.red)
        human_user = match.red if human_is_red else match.yellow
        bot_user = match.yellow if human_is_red else match.red
        human_color = COLOR_RED if human_is_red else COLOR_YELLOW

        if winner_color is None:
            human_res = RESULT_DRAW
        elif winner_color == human_color:
            human_res = RESULT_WIN
        else:
            human_res = RESULT_LOSS

        human_record = self.users.get(human_user)
        new_elo = human_record.elo if human_record is not None else DEFAULT_ELO
        human_delta = 0

        if human_record is not None:
            human_delta = _compute_bot_elo_delta(human_record.elo, BOT_ELOS[bot_user], human_res)
            human_record.elo += human_delta
            new_elo = human_record.elo
            if human_res == RESULT_WIN:
                human_record.bot_wins += 1
            elif human_res == RESULT_LOSS:
                human_record.bot_losses += 1
            else:
                human_record.bot_draws += 1

        finished_record = MockFinishedGame(
            game_id=match.game_id,
            red=match.red,
            yellow=match.yellow,
            winner=winner_color or COLOR_DRAW,
            reason=reason,
            red_elo_delta=human_delta if human_is_red else 0,
            yellow_elo_delta=0 if human_is_red else human_delta,
            is_bot_match=True,
            moves=list(match.moves),
            ended_at=int(time.time()),
        )
        self.finished_games[match.game_id] = finished_record
        self.finished_order.append(match.game_id)

        if human_user in self.active_sessions:
            self.rematch_states[human_user] = MockRematchState(
                last_opponent=bot_user,
                last_color=human_color,
                last_turn_time=match.turn_time,
            )
        else:
            self.rematch_states.pop(human_user, None)

        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        if human_user in self.active_sessions:
            self.active_sessions[human_user] = STATUS_IDLE
            handler = self.handlers.get(human_user)
            if handler is not None:
                deliveries.append(
                    (
                        handler,
                        {
                            "type": EVT_GAME_OVER,
                            "game_id": match.game_id,
                            "result": human_res,
                            "reason": reason,
                            "elo_delta": human_delta,
                            "new_elo": new_elo,
                        },
                    )
                )
            deliveries.extend(self.build_status_broadcasts_locked(human_user, STATUS_IDLE))
        return deliveries

    def invalidate_rematch_locked(self, username: str) -> list[tuple[MockHandler, dict[str, Any]]]:
        """Invalidate rematch for both players when ``username`` leaves IDLE (#17, #29)."""
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        self.rematch_offline_peers.pop(username, None)
        state = self.rematch_states.pop(username, None)
        if state is None:
            return deliveries
        peer = state.last_opponent
        peer_state = self.rematch_states.get(peer)
        if peer_state is not None and peer_state.last_opponent == username:
            self.rematch_states.pop(peer, None)
            if peer_state.offered or state.offered:
                peer_handler = self.handlers.get(peer)
                if peer_handler is not None:
                    deliveries.append(
                        (peer_handler, {"type": EVT_REMATCH_DECLINED, "user": username})
                    )
            elif username not in self.active_sessions:
                self.rematch_offline_peers[peer] = username
        return deliveries

    def sweep_timed_out_matches_locked(
        self, now: float | None = None
    ) -> list[tuple[MockHandler, dict[str, Any]]]:
        """Finish matches whose active turn exceeded ``turn_time`` (must hold lock)."""
        if now is None:
            now = time.monotonic()
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        for match in list(self.matches.values()):
            if match.finished or match.turn_time <= 0:
                continue
            if now - match.turn_start >= float(match.turn_time):
                winner = COLOR_YELLOW if match.current_turn == COLOR_RED else COLOR_RED
                deliveries.extend(self.finish_match_locked(match, winner, REASON_TIMEOUT))
        return deliveries

    def sweep_timed_out_matches(self) -> None:
        """Sweep timed-out matches and deliver notifications outside the lock."""
        with self.lock:
            deliveries = self.sweep_timed_out_matches_locked()
        _dispatch_deliveries(deliveries)


def _dispatch_deliveries(deliveries: list[tuple[MockHandler, dict[str, Any]]]) -> None:
    """Send queued NDJSON messages safely without holding shared state lock."""
    for handler, message in deliveries:
        try:
            handler._send_json(message)
        except OSError:
            pass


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
    """Per-connection NDJSON v2.1 handler implementing framing, auth, and Week 2 lobby."""

    def setup(self) -> None:
        self.state: MockState = self.server.state  # type: ignore[attr-defined]
        self.username: str | None = None
        self._send_lock = threading.Lock()
        if hasattr(self.server, "register_connection"):
            self.server.register_connection(self.request)  # type: ignore[attr-defined]

    def handle(self) -> None:
        buffer = bytearray()
        discarding_oversized = False
        last_active = time.monotonic()
        idle_timeout = self.state.idle_timeout
        if idle_timeout is not None:
            self.request.settimeout(min(0.25, max(0.02, idle_timeout / 4.0)))
        try:
            while True:
                try:
                    chunk = self.request.recv(MAX_LINE_BYTES)
                except socket.timeout:
                    if idle_timeout is not None and time.monotonic() - last_active >= idle_timeout:
                        break
                    continue
                if not chunk:
                    break
                last_active = time.monotonic()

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
        username = self.username
        if username is None:
            return
        self.username = None
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        with self.state.lock:
            if self.state.handlers.get(username) is self:
                self.state.handlers.pop(username, None)
            was_active = username in self.state.active_sessions
            self.state.active_sessions.pop(username, None)

            deliveries.extend(self.state.cancel_challenges_involving_locked(username))
            deliveries.extend(self.state.invalidate_rematch_locked(username))

            match_id = self.state.user_match.get(username)
            if match_id is not None:
                match = self.state.matches.get(match_id)
                if match is not None and not match.finished:
                    winner = COLOR_YELLOW if match.red == username else COLOR_RED
                    deliveries.extend(
                        self.state.finish_match_locked(match, winner, REASON_DISCONNECT)
                    )

            room_id = self.state.user_room.pop(username, None)
            if room_id is not None:
                room = self.state.rooms.pop(room_id, None)
                if room is not None:
                    other = room.guest if room.host == username else room.host
                    if other is not None:
                        self.state.user_room.pop(other, None)
                        if other in self.state.active_sessions:
                            self.state.active_sessions[other] = STATUS_IDLE
                            deliveries.extend(
                                self.state.build_status_broadcasts_locked(other, STATUS_IDLE)
                            )

            if was_active:
                deliveries.extend(
                    self.state.build_status_broadcasts_locked(username, STATUS_OFFLINE)
                )

        _dispatch_deliveries(deliveries)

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

        if not is_known_command(cmd_type):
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
            self._handle_list_rooms(cmd_id)
            return False
        if cmd_type == CMD_CREATE_ROOM:
            self._handle_create_room(cmd_id, request)
            return False
        if cmd_type == CMD_JOIN_ROOM:
            self._handle_join_room(cmd_id, request)
            return False
        if cmd_type == CMD_LEAVE_ROOM:
            self._handle_leave_room(cmd_id)
            return False
        if cmd_type == CMD_CHALLENGE:
            self._handle_challenge(cmd_id, request)
            return False
        if cmd_type == CMD_ACCEPT:
            self._handle_accept(cmd_id, request)
            return False
        if cmd_type == CMD_DECLINE:
            self._handle_decline(cmd_id, request)
            return False
        if cmd_type == CMD_PLAY_BOT:
            self._handle_play_bot(cmd_id, request)
            return False
        if cmd_type == CMD_MOVE:
            self._handle_move(cmd_id, request)
            return False
        if cmd_type == CMD_SYNC:
            self._handle_sync(cmd_id)
            return False
        if cmd_type == CMD_RESIGN:
            self._handle_resign(cmd_id)
            return False
        if cmd_type == CMD_DRAW_OFFER:
            self._handle_draw_offer(cmd_id)
            return False
        if cmd_type == CMD_DRAW_ACCEPT:
            self._handle_draw_accept(cmd_id)
            return False
        if cmd_type == CMD_DRAW_DECLINE:
            self._handle_draw_decline(cmd_id)
            return False
        if cmd_type == CMD_REMATCH:
            self._handle_rematch(cmd_id)
            return False
        if cmd_type == CMD_REMATCH_DECLINE:
            self._handle_rematch_decline(cmd_id)
            return False
        if cmd_type == CMD_HISTORY:
            self._handle_history(cmd_id, request)
            return False
        if cmd_type == CMD_GET_GAME:
            self._handle_get_game(cmd_id, request)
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

        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        with self.state.lock:
            record = self.state.users.get(user)
            if record is None or record.is_bot or record.password != password:
                self._send_json(_err(cmd_id, ERR_BAD_CREDENTIALS))
                return
            if user in self.state.active_sessions:
                self._send_json(_err(cmd_id, ERR_ALREADY_LOGGED_IN))
                return
            self.state.active_sessions[user] = STATUS_IDLE
            self.state.handlers[user] = self
            self.username = user
            elo = record.elo
            deliveries = self.state.build_status_broadcasts_locked(user, STATUS_IDLE)

        self._send_json(_ok(cmd_id, CMD_LOGIN, elo=elo))
        _dispatch_deliveries(deliveries)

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
        assert self.username is not None
        with self.state.lock:
            if self.state.active_sessions.get(self.username) not in (
                STATUS_IDLE,
                STATUS_IN_ROOM,
            ):
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return
            entries = sorted(
                self.state.active_sessions.items(),
                key=lambda item: (_STATUS_PRIORITY.get(item[1], 99), item[0]),
            )[:MAX_LIST_PLAYERS_LIMIT]
            players = [
                {
                    "user": uname,
                    "elo": self.state.users[uname].elo
                    if uname in self.state.users
                    else DEFAULT_ELO,
                    "status": status,
                }
                for uname, status in entries
            ]
        self._send_json(_ok(cmd_id, CMD_LIST_PLAYERS, players=players))

    def _handle_list_rooms(self, cmd_id: int) -> None:
        assert self.username is not None
        with self.state.lock:
            if self.state.active_sessions.get(self.username) not in (
                STATUS_IDLE,
                STATUS_IN_ROOM,
            ):
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return
            rooms = [
                {
                    "room_id": r.room_id,
                    "host": r.host,
                    "players": r.player_count,
                    "status": r.status,
                    "turn_time": r.turn_time,
                }
                for r in sorted(self.state.rooms.values(), key=lambda rm: rm.room_id)[
                    :MAX_LIST_ROOMS_LIMIT
                ]
            ]
        self._send_json(_ok(cmd_id, CMD_LIST_ROOMS, rooms=rooms))

    def _handle_create_room(self, cmd_id: int, request: dict[str, Any]) -> None:
        if "turn_time" in request:
            turn_time = request["turn_time"]
            if not _is_strict_int(turn_time) or not is_valid_turn_time(turn_time):
                self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
                return
        else:
            turn_time = DEFAULT_TURN_TIME_SEC

        assert self.username is not None
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        with self.state.lock:
            if self.state.active_sessions.get(self.username) != STATUS_IDLE:
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return

            deliveries.extend(self.state.sweep_expired_challenges_locked())
            deliveries.extend(self.state.cancel_challenges_involving_locked(self.username))
            deliveries.extend(self.state.invalidate_rematch_locked(self.username))

            room_id = self.state.next_room_id
            self.state.next_room_id += 1
            room = MockRoom(room_id=room_id, host=self.username, turn_time=turn_time)
            self.state.rooms[room_id] = room
            self.state.user_room[self.username] = room_id
            self.state.active_sessions[self.username] = STATUS_IN_ROOM
            deliveries.extend(
                self.state.build_status_broadcasts_locked(self.username, STATUS_IN_ROOM)
            )

        self._send_json(_ok(cmd_id, CMD_CREATE_ROOM, room_id=room_id, turn_time=turn_time))
        _dispatch_deliveries(deliveries)

    def _handle_join_room(self, cmd_id: int, request: dict[str, Any]) -> None:
        room_id = request.get("room_id")
        if not _is_strict_int(room_id) or room_id <= 0:
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return

        assert self.username is not None
        guest = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        with self.state.lock:
            if self.state.active_sessions.get(guest) != STATUS_IDLE:
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return

            room = self.state.rooms.get(room_id)
            if room is None:
                self._send_json(_err(cmd_id, ERR_ROOM_NOT_FOUND))
                return
            if room.status != ROOM_STATUS_WAITING or room.guest is not None:
                self._send_json(_err(cmd_id, ERR_ROOM_FULL))
                return

            host = room.host
            deliveries.extend(self.state.sweep_expired_challenges_locked())
            deliveries.extend(self.state.cancel_challenges_involving_locked(guest))
            deliveries.extend(self.state.cancel_challenges_involving_locked(host))
            deliveries.extend(self.state.invalidate_rematch_locked(guest))
            deliveries.extend(self.state.invalidate_rematch_locked(host))

            room.guest = guest
            room.status = ROOM_STATUS_PLAYING
            self.state.user_room[guest] = room_id
            _match, match_deliveries = self.state.create_pvp_match_locked(
                host, guest, room.turn_time, room_id=room_id
            )
            deliveries.extend(match_deliveries)

        self._send_json(_ok(cmd_id, CMD_JOIN_ROOM, room_id=room_id))
        _dispatch_deliveries(deliveries)

    def _handle_leave_room(self, cmd_id: int) -> None:
        assert self.username is not None
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        with self.state.lock:
            if self.state.active_sessions.get(self.username) != STATUS_IN_ROOM:
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return
            room_id = self.state.user_room.pop(self.username, None)
            if room_id is not None:
                room = self.state.rooms.get(room_id)
                if room is not None and room.status == ROOM_STATUS_WAITING:
                    self.state.rooms.pop(room_id, None)
            self.state.active_sessions[self.username] = STATUS_IDLE
            deliveries.extend(
                self.state.build_status_broadcasts_locked(self.username, STATUS_IDLE)
            )

        self._send_json(_ok(cmd_id, CMD_LEAVE_ROOM))
        _dispatch_deliveries(deliveries)

    def _handle_challenge(self, cmd_id: int, request: dict[str, Any]) -> None:
        target = request.get("user")
        if not isinstance(target, str) or not target:
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return
        if "turn_time" in request:
            turn_time = request["turn_time"]
            if not _is_strict_int(turn_time) or not is_valid_turn_time(turn_time):
                self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
                return
        else:
            turn_time = DEFAULT_TURN_TIME_SEC

        assert self.username is not None
        sender = self.username
        if target == sender:
            self._send_json(_err(cmd_id, ERR_CANNOT_CHALLENGE_SELF))
            return

        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        error_code: int | None = None
        with self.state.lock:
            deliveries.extend(self.state.sweep_expired_challenges_locked())

            if self.state.active_sessions.get(sender) != STATUS_IDLE:
                error_code = ERR_INVALID_STATE
            elif sender in self.state.outgoing_challenges:
                error_code = ERR_INVALID_STATE
            elif target not in self.state.active_sessions:
                error_code = ERR_PLAYER_NOT_FOUND
            else:
                cross = self.state.outgoing_challenges.get(target)
                if cross is not None and cross.target == sender:
                    self.state.outgoing_challenges.pop(target, None)
                    target_handler = self.state.handlers.get(target)
                    if target_handler is not None:
                        deliveries.append(
                            (target_handler, {"type": EVT_CHALLENGE_EXPIRED, "user": sender})
                        )
                    error_code = ERR_INVALID_STATE
                elif self.state.active_sessions.get(target) != STATUS_IDLE:
                    error_code = ERR_PLAYER_BUSY
                else:
                    self.state.outgoing_challenges[sender] = MockChallenge(
                        challenger=sender,
                        target=target,
                        turn_time=turn_time,
                        created_at=time.monotonic(),
                    )
                    target_handler = self.state.handlers.get(target)
                    if target_handler is not None:
                        deliveries.append(
                            (target_handler, {"type": EVT_CHALLENGED, "from": sender})
                        )

        if error_code is not None:
            self._send_json(_err(cmd_id, error_code))
            _dispatch_deliveries(deliveries)
            return

        self._send_json(_ok(cmd_id, CMD_CHALLENGE))
        _dispatch_deliveries(deliveries)

    def _handle_accept(self, cmd_id: int, request: dict[str, Any]) -> None:
        challenger = request.get("user")
        if not isinstance(challenger, str) or not challenger:
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return

        assert self.username is not None
        accepter = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        error_code: int | None = None

        with self.state.lock:
            deliveries.extend(self.state.sweep_expired_challenges_locked())

            if self.state.active_sessions.get(accepter) != STATUS_IDLE:
                error_code = ERR_INVALID_STATE
            else:
                ch = self.state.outgoing_challenges.get(challenger)
                if ch is None or ch.target != accepter:
                    error_code = ERR_NO_SUCH_CHALLENGE
                elif self.state.active_sessions.get(challenger) != STATUS_IDLE:
                    self.state.outgoing_challenges.pop(challenger, None)
                    error_code = ERR_NO_SUCH_CHALLENGE
                else:
                    self.state.outgoing_challenges.pop(challenger, None)
                    deliveries.extend(self.state.cancel_challenges_involving_locked(challenger))
                    deliveries.extend(self.state.cancel_challenges_involving_locked(accepter))
                    deliveries.extend(self.state.invalidate_rematch_locked(challenger))
                    deliveries.extend(self.state.invalidate_rematch_locked(accepter))

                    _match, match_deliveries = self.state.create_pvp_match_locked(
                        challenger, accepter, ch.turn_time, room_id=None
                    )
                    deliveries.extend(match_deliveries)

        if error_code is not None:
            self._send_json(_err(cmd_id, error_code))
            _dispatch_deliveries(deliveries)
            return

        self._send_json(_ok(cmd_id, CMD_ACCEPT))
        _dispatch_deliveries(deliveries)

    def _handle_play_bot(self, cmd_id: int, request: dict[str, Any]) -> None:
        difficulty = request.get("difficulty")
        if not isinstance(difficulty, str) or difficulty not in BOT_USERS:
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return

        if "turn_time" in request:
            turn_time = request["turn_time"]
            if not _is_strict_int(turn_time) or not is_valid_turn_time(turn_time):
                self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
                return
        else:
            turn_time = DEFAULT_TURN_TIME_SEC

        assert self.username is not None
        sender = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        with self.state.lock:
            if self.state.active_sessions.get(sender) != STATUS_IDLE:
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return
            deliveries.extend(self.state.sweep_expired_challenges_locked())
            deliveries.extend(self.state.cancel_challenges_involving_locked(sender))
            deliveries.extend(self.state.invalidate_rematch_locked(sender))
            _match, match_deliveries = self.state.create_match_locked(
                sender,
                BOT_USERS[difficulty],
                turn_time,
                room_id=None,
                is_bot_match=True,
                bot_difficulty=difficulty,
            )
            deliveries.extend(match_deliveries)

        self._send_json(_ok(cmd_id, CMD_PLAY_BOT))
        _dispatch_deliveries(deliveries)

    def _handle_decline(self, cmd_id: int, request: dict[str, Any]) -> None:
        challenger = request.get("user")
        if not isinstance(challenger, str) or not challenger:
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return

        assert self.username is not None
        decliner = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        error_code: int | None = None

        with self.state.lock:
            deliveries.extend(self.state.sweep_expired_challenges_locked())

            if self.state.active_sessions.get(decliner) != STATUS_IDLE:
                error_code = ERR_INVALID_STATE
            else:
                ch = self.state.outgoing_challenges.get(challenger)
                if ch is None or ch.target != decliner:
                    error_code = ERR_NO_SUCH_CHALLENGE
                else:
                    self.state.outgoing_challenges.pop(challenger, None)
                    c_handler = self.state.handlers.get(challenger)
                    if c_handler is not None:
                        deliveries.append(
                            (
                                c_handler,
                                {"type": EVT_CHALLENGE_DECLINED, "user": decliner},
                            )
                        )

        if error_code is not None:
            self._send_json(_err(cmd_id, error_code))
            _dispatch_deliveries(deliveries)
            return

        self._send_json(_ok(cmd_id, CMD_DECLINE))
        _dispatch_deliveries(deliveries)

    def _handle_move(self, cmd_id: int, request: dict[str, Any]) -> None:
        assert self.username is not None
        sender = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        ok_payload: dict[str, Any] | None = None
        error_code: int | None = None

        with self.state.lock:
            match_id = self.state.user_match.get(sender)
            match = self.state.matches.get(match_id) if match_id is not None else None
            if (
                self.state.active_sessions.get(sender) != STATUS_IN_GAME
                or match is None
                or match.finished
            ):
                error_code = ERR_INVALID_STATE
            else:
                my_color = COLOR_RED if match.red == sender else COLOR_YELLOW
                opp_user = match.yellow if my_color == COLOR_RED else match.red
                if match.current_turn != my_color:
                    error_code = ERR_NOT_YOUR_TURN
                else:
                    col = request.get("col")
                    if not _is_strict_int(col):
                        error_code = ERR_BAD_ARGUMENTS
                    elif not (0 <= col < BOARD_COLS):
                        error_code = ERR_INVALID_COLUMN
                    elif match.grid[BOARD_ROWS - 1][col] != "":
                        error_code = ERR_COLUMN_FULL
                    else:
                        placed_row = _drop_piece(match.grid, col, my_color)
                        match.moves.append(col)
                        match.draw_offer_by = None
                        match.turn_start = time.monotonic()
                        ok_payload = _ok(cmd_id, CMD_MOVE, col=col, row=placed_row)

                        opp_handler = (
                            None if match.is_bot_match else self.state.handlers.get(opp_user)
                        )
                        if opp_handler is not None:
                            deliveries.append(
                                (
                                    opp_handler,
                                    {"type": EVT_OPP_MOVE, "col": col, "row": placed_row},
                                )
                            )

                        if _check_win(match.grid, placed_row, col, my_color):
                            deliveries.extend(
                                self.state.finish_match_locked(match, my_color, REASON_CONNECT4)
                            )
                        elif len(match.moves) >= TOTAL_CELLS:
                            deliveries.extend(
                                self.state.finish_match_locked(match, None, REASON_BOARD_FULL)
                            )
                        elif match.is_bot_match:
                            bot_color = COLOR_YELLOW if my_color == COLOR_RED else COLOR_RED
                            diff = match.bot_difficulty or _BOT_DIFFICULTY_BY_USER.get(
                                opp_user, BOT_DIFFICULTY_MEDIUM
                            )
                            bot_col = _bot_choose_move(match.grid, bot_color, diff)
                            bot_row = _drop_piece(match.grid, bot_col, bot_color)
                            match.moves.append(bot_col)
                            match.turn_start = time.monotonic()
                            deliveries.append(
                                (self, {"type": EVT_OPP_MOVE, "col": bot_col, "row": bot_row})
                            )
                            if _check_win(match.grid, bot_row, bot_col, bot_color):
                                deliveries.extend(
                                    self.state.finish_match_locked(match, bot_color, REASON_CONNECT4)
                                )
                            elif len(match.moves) >= TOTAL_CELLS:
                                deliveries.extend(
                                    self.state.finish_match_locked(match, None, REASON_BOARD_FULL)
                                )
                            else:
                                match.current_turn = my_color
                        else:
                            match.current_turn = (
                                COLOR_YELLOW if my_color == COLOR_RED else COLOR_RED
                            )

        if error_code is not None:
            self._send_json(_err(cmd_id, error_code))
            return

        assert ok_payload is not None
        self._send_json(ok_payload)
        _dispatch_deliveries(deliveries)

    def _handle_sync(self, cmd_id: int) -> None:
        assert self.username is not None
        sender = self.username
        with self.state.lock:
            match_id = self.state.user_match.get(sender)
            match = self.state.matches.get(match_id) if match_id is not None else None
            if (
                self.state.active_sessions.get(sender) != STATUS_IN_GAME
                or match is None
                or match.finished
            ):
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return
            board_rows = _board_to_sync_strings(match.grid)
            turn = match.current_turn

        self._send_json(_ok(cmd_id, CMD_SYNC, board=board_rows, turn=turn))

    def _handle_resign(self, cmd_id: int) -> None:
        assert self.username is not None
        sender = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        with self.state.lock:
            match_id = self.state.user_match.get(sender)
            match = self.state.matches.get(match_id) if match_id is not None else None
            if (
                self.state.active_sessions.get(sender) != STATUS_IN_GAME
                or match is None
                or match.finished
            ):
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return
            winner = COLOR_YELLOW if match.red == sender else COLOR_RED
            deliveries.extend(self.state.finish_match_locked(match, winner, REASON_RESIGN))

        self._send_json(_ok(cmd_id, CMD_RESIGN))
        _dispatch_deliveries(deliveries)

    def _handle_draw_offer(self, cmd_id: int) -> None:
        assert self.username is not None
        sender = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        with self.state.lock:
            match_id = self.state.user_match.get(sender)
            match = self.state.matches.get(match_id) if match_id is not None else None
            if (
                self.state.active_sessions.get(sender) != STATUS_IN_GAME
                or match is None
                or match.finished
                or match.is_bot_match
                or match.draw_offer_by is not None
            ):
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return
            match.draw_offer_by = sender
            opp = match.yellow if match.red == sender else match.red
            opp_handler = self.state.handlers.get(opp)
            if opp_handler is not None:
                deliveries.append((opp_handler, {"type": EVT_DRAW_OFFERED}))

        self._send_json(_ok(cmd_id, CMD_DRAW_OFFER))
        _dispatch_deliveries(deliveries)

    def _handle_draw_accept(self, cmd_id: int) -> None:
        assert self.username is not None
        sender = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        with self.state.lock:
            match_id = self.state.user_match.get(sender)
            match = self.state.matches.get(match_id) if match_id is not None else None
            if (
                self.state.active_sessions.get(sender) != STATUS_IN_GAME
                or match is None
                or match.finished
            ):
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return
            if match.draw_offer_by is None or match.draw_offer_by == sender:
                self._send_json(_err(cmd_id, ERR_NO_PENDING_OFFER))
                return
            match.draw_offer_by = None
            deliveries.extend(self.state.finish_match_locked(match, None, REASON_DRAW_AGREED))

        self._send_json(_ok(cmd_id, CMD_DRAW_ACCEPT))
        _dispatch_deliveries(deliveries)

    def _handle_draw_decline(self, cmd_id: int) -> None:
        assert self.username is not None
        sender = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        with self.state.lock:
            match_id = self.state.user_match.get(sender)
            match = self.state.matches.get(match_id) if match_id is not None else None
            if (
                self.state.active_sessions.get(sender) != STATUS_IN_GAME
                or match is None
                or match.finished
            ):
                self._send_json(_err(cmd_id, ERR_INVALID_STATE))
                return
            if match.draw_offer_by is None or match.draw_offer_by == sender:
                self._send_json(_err(cmd_id, ERR_NO_PENDING_OFFER))
                return
            offerer = match.draw_offer_by
            match.draw_offer_by = None
            offerer_handler = self.state.handlers.get(offerer)
            if offerer_handler is not None:
                deliveries.append((offerer_handler, {"type": EVT_DRAW_DECLINED}))

        self._send_json(_ok(cmd_id, CMD_DRAW_DECLINE))
        _dispatch_deliveries(deliveries)

    def _handle_rematch(self, cmd_id: int) -> None:
        assert self.username is not None
        sender = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        error_code: int | None = None

        with self.state.lock:
            my_state = self.state.rematch_states.get(sender)
            if self.state.active_sessions.get(sender) != STATUS_IDLE:
                error_code = ERR_INVALID_STATE
            elif my_state is None:
                offline_opp = self.state.rematch_offline_peers.pop(sender, None)
                if offline_opp is not None and offline_opp not in self.state.active_sessions:
                    error_code = ERR_PLAYER_NOT_FOUND
                else:
                    error_code = ERR_INVALID_STATE
            elif not my_state.available or my_state.offered:
                error_code = ERR_INVALID_STATE
            else:
                opp = my_state.last_opponent
                if is_bot_user(opp):
                    new_my_color = opposite_color(my_state.last_color)
                    if new_my_color == COLOR_RED:
                        red_user, yellow_user = sender, opp
                    else:
                        red_user, yellow_user = opp, sender
                    turn_time = my_state.last_turn_time
                    deliveries.extend(self.state.cancel_challenges_involving_locked(sender))
                    _match, match_deliveries = self.state.create_match_locked(
                        red_user,
                        yellow_user,
                        turn_time,
                        room_id=None,
                        is_bot_match=True,
                        bot_difficulty=_BOT_DIFFICULTY_BY_USER.get(opp, BOT_DIFFICULTY_MEDIUM),
                    )
                    deliveries.extend(match_deliveries)
                elif opp not in self.state.active_sessions:
                    self.state.rematch_states.pop(sender, None)
                    error_code = ERR_PLAYER_NOT_FOUND
                else:
                    opp_state = self.state.rematch_states.get(opp)
                    if (
                        self.state.active_sessions.get(opp) != STATUS_IDLE
                        or opp_state is None
                        or not opp_state.available
                        or opp_state.last_opponent != sender
                    ):
                        self.state.rematch_states.pop(sender, None)
                        error_code = ERR_INVALID_STATE
                    elif opp_state.offered:
                        # Both sides agreed -> swap RED <-> YELLOW keeping turn_time
                        new_my_color = opposite_color(my_state.last_color)
                        if new_my_color == COLOR_RED:
                            red_user, yellow_user = sender, opp
                        else:
                            red_user, yellow_user = opp, sender
                        turn_time = my_state.last_turn_time
                        deliveries.extend(self.state.cancel_challenges_involving_locked(sender))
                        deliveries.extend(self.state.cancel_challenges_involving_locked(opp))
                        _match, match_deliveries = self.state.create_pvp_match_locked(
                            red_user, yellow_user, turn_time, room_id=None
                        )
                        deliveries.extend(match_deliveries)
                    else:
                        my_state.offered = True
                        opp_handler = self.state.handlers.get(opp)
                        if opp_handler is not None:
                            deliveries.append((opp_handler, {"type": EVT_REMATCH_OFFERED}))

        if error_code is not None:
            self._send_json(_err(cmd_id, error_code))
            return

        self._send_json(_ok(cmd_id, CMD_REMATCH))
        _dispatch_deliveries(deliveries)

    def _handle_rematch_decline(self, cmd_id: int) -> None:
        assert self.username is not None
        sender = self.username
        deliveries: list[tuple[MockHandler, dict[str, Any]]] = []
        error_code: int | None = None

        with self.state.lock:
            my_state = self.state.rematch_states.get(sender)
            if self.state.active_sessions.get(sender) != STATUS_IDLE:
                error_code = ERR_INVALID_STATE
            elif my_state is None or not my_state.available:
                error_code = ERR_NO_PENDING_OFFER
            else:
                opp = my_state.last_opponent
                opp_state = self.state.rematch_states.get(opp)
                if opp_state is None or not opp_state.offered:
                    error_code = ERR_NO_PENDING_OFFER
                else:
                    self.state.rematch_states.pop(sender, None)
                    self.state.rematch_states.pop(opp, None)
                    opp_handler = self.state.handlers.get(opp)
                    if opp_handler is not None:
                        deliveries.append(
                            (opp_handler, {"type": EVT_REMATCH_DECLINED, "user": sender})
                        )

        if error_code is not None:
            self._send_json(_err(cmd_id, error_code))
            return

        self._send_json(_ok(cmd_id, CMD_REMATCH_DECLINE))
        _dispatch_deliveries(deliveries)

    def _handle_history(self, cmd_id: int, request: dict[str, Any]) -> None:
        assert self.username is not None
        sender = self.username
        limit = request.get("limit", HISTORY_DEFAULT_LIMIT)
        if not _is_strict_int(limit) or not (1 <= limit <= HISTORY_MAX_LIMIT):
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return

        mode: str | None = None
        if "mode" in request and request["mode"] is not None:
            mode = request["mode"]
            if mode not in (HISTORY_MODE_PVP, HISTORY_MODE_BOT):
                self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
                return

        games: list[dict[str, Any]] = []
        with self.state.lock:
            for gid in reversed(self.state.finished_order):
                rec = self.state.finished_games.get(gid)
                if rec is None or (rec.red != sender and rec.yellow != sender):
                    continue
                if mode == HISTORY_MODE_PVP and rec.is_bot_match:
                    continue
                if mode == HISTORY_MODE_BOT and not rec.is_bot_match:
                    continue

                is_red = rec.red == sender
                opponent = rec.yellow if is_red else rec.red
                if rec.winner == COLOR_DRAW:
                    result = RESULT_DRAW
                elif (rec.winner == COLOR_RED and is_red) or (
                    rec.winner == COLOR_YELLOW and not is_red
                ):
                    result = RESULT_WIN
                else:
                    result = RESULT_LOSS
                elo_delta = rec.red_elo_delta if is_red else rec.yellow_elo_delta
                games.append(
                    {
                        "game_id": rec.game_id,
                        "opponent": opponent,
                        "result": result,
                        "elo_delta": elo_delta,
                        "time": rec.ended_at,
                    }
                )
                if len(games) >= limit:
                    break

        self._send_json(_ok(cmd_id, CMD_HISTORY, games=games))

    def _handle_get_game(self, cmd_id: int, request: dict[str, Any]) -> None:
        game_id = request.get("game_id")
        if not _is_strict_int(game_id) or game_id <= 0:
            self._send_json(_err(cmd_id, ERR_BAD_ARGUMENTS))
            return

        with self.state.lock:
            rec = self.state.finished_games.get(game_id)
            if rec is None:
                self._send_json(_err(cmd_id, ERR_GAME_NOT_FOUND))
                return
            payload = {
                "game_id": rec.game_id,
                "red": rec.red,
                "yellow": rec.yellow,
                "winner": rec.winner,
                "moves": list(rec.moves),
            }

        self._send_json(_ok(cmd_id, CMD_GET_GAME, **payload))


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
        self._stop_sweeper = threading.Event()
        super().__init__(server_address, RequestHandlerClass)
        self._sweeper_thread = threading.Thread(
            target=self._challenge_sweeper_loop,
            name="mock-challenge-sweeper",
            daemon=True,
        )
        self._sweeper_thread.start()

    def _challenge_sweeper_loop(self) -> None:
        interval = min(0.25, max(0.05, self.state.challenge_timeout / 4.0))
        while not self._stop_sweeper.wait(interval):
            self.state.sweep_expired_challenges()
            self.state.sweep_timed_out_matches()

    def register_connection(self, sock: socket.socket) -> None:
        with self._conns_lock:
            self._connections.add(sock)

    def unregister_connection(self, sock: socket.socket) -> None:
        with self._conns_lock:
            self._connections.discard(sock)

    def server_close(self) -> None:
        self._stop_sweeper.set()
        if self._sweeper_thread.is_alive():
            self._sweeper_thread.join(timeout=1.0)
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
