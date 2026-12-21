"""Shared NDJSON v2.1 protocol constants, error mappings, and validators.

Synchronized with ``server_c/protocol.h`` and ``protocol_ndjson.md``.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# 1. Protocol Version & Transport Configuration
# ---------------------------------------------------------------------------

PROTOCOL_VERSION = "2.1"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5000

MAX_LINE_BYTES = 4096
RECV_BUF_SIZE = 8192

PING_INTERVAL_MS = 15000
PING_INTERVAL_SEC = 15.0
TIMEOUT_SEC = 45
CHALLENGE_TIMEOUT_SEC = 30
DEFAULT_TURN_TIME_SEC = 30
MIN_TURN_TIME_SEC = 5
MAX_TURN_TIME_SEC = 120
MAX_PAUSE_SEC = 60

# ---------------------------------------------------------------------------
# 2. Format & Validation Limits
# ---------------------------------------------------------------------------

USERNAME_MIN_LEN = 3
USERNAME_MAX_LEN = 16
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,16}$")

PASSWORD_MIN_LEN = 6
PASSWORD_MAX_LEN = 32

MAX_LIST_PLAYERS_LIMIT = 40
MAX_LIST_ROOMS_LIMIT = 40

HISTORY_DEFAULT_LIMIT = 20
HISTORY_MAX_LIMIT = 30

# ---------------------------------------------------------------------------
# 3. Connect Four Board, Bot AI & ELO Constants
# ---------------------------------------------------------------------------

BOARD_ROWS = 6
BOARD_COLS = 7
TOTAL_CELLS = BOARD_ROWS * BOARD_COLS  # 42
CONNECT_TARGET = 4

DEFAULT_ELO = 1200
ELO_K_FACTOR = 32

BOT_EASY_ELO = 800
BOT_MEDIUM_ELO = 1200
BOT_HARD_ELO = 1600

CELL_EMPTY = "."
CELL_RED = "R"
CELL_YELLOW = "Y"

# ---------------------------------------------------------------------------
# 4. String Literals for Protocol Values
# ---------------------------------------------------------------------------

COLOR_RED = "RED"
COLOR_YELLOW = "YELLOW"
COLOR_DRAW = "DRAW"

BOT_DIFFICULTY_EASY = "EASY"
BOT_DIFFICULTY_MEDIUM = "MEDIUM"
BOT_DIFFICULTY_HARD = "HARD"

BOT_USER_EASY = "BOT_EASY"
BOT_USER_MEDIUM = "BOT_MEDIUM"
BOT_USER_HARD = "BOT_HARD"

BOT_USERS: dict[str, str] = {
    BOT_DIFFICULTY_EASY: BOT_USER_EASY,
    BOT_DIFFICULTY_MEDIUM: BOT_USER_MEDIUM,
    BOT_DIFFICULTY_HARD: BOT_USER_HARD,
}

BOT_ELOS: dict[str, int] = {
    BOT_USER_EASY: BOT_EASY_ELO,
    BOT_USER_MEDIUM: BOT_MEDIUM_ELO,
    BOT_USER_HARD: BOT_HARD_ELO,
}

STATUS_OFFLINE = "OFFLINE"
STATUS_IDLE = "IDLE"
STATUS_IN_ROOM = "IN_ROOM"
STATUS_IN_GAME = "IN_GAME"

ROOM_STATUS_WAITING = "WAITING"
ROOM_STATUS_PLAYING = "PLAYING"

RESULT_WIN = "WIN"
RESULT_LOSS = "LOSS"
RESULT_DRAW = "DRAW"

REASON_CONNECT4 = "CONNECT4"
REASON_BOARD_FULL = "BOARD_FULL"
REASON_RESIGN = "RESIGN"
REASON_DRAW_AGREED = "DRAW_AGREED"
REASON_DISCONNECT = "DISCONNECT"
REASON_TIMEOUT = "TIMEOUT"

HISTORY_MODE_PVP = "PVP"
HISTORY_MODE_BOT = "BOT"

# ---------------------------------------------------------------------------
# 5. Message Types: Responses, Client Commands, Server Events
# ---------------------------------------------------------------------------

MSG_TYPE_OK = "OK"
MSG_TYPE_ERR = "ERR"

CMD_REGISTER = "REGISTER"
CMD_LOGIN = "LOGIN"
CMD_LOGOUT = "LOGOUT"
CMD_CHANGEPASS = "CHANGEPASS"
CMD_PROFILE = "PROFILE"
CMD_LIST_PLAYERS = "LIST_PLAYERS"
CMD_CREATE_ROOM = "CREATE_ROOM"
CMD_JOIN_ROOM = "JOIN_ROOM"
CMD_LEAVE_ROOM = "LEAVE_ROOM"
CMD_LIST_ROOMS = "LIST_ROOMS"
CMD_CHALLENGE = "CHALLENGE"
CMD_ACCEPT = "ACCEPT"
CMD_DECLINE = "DECLINE"
CMD_PLAY_BOT = "PLAY_BOT"
CMD_MOVE = "MOVE"
CMD_SYNC = "SYNC"
CMD_RESIGN = "RESIGN"
CMD_DRAW_OFFER = "DRAW_OFFER"
CMD_DRAW_ACCEPT = "DRAW_ACCEPT"
CMD_DRAW_DECLINE = "DRAW_DECLINE"
CMD_PAUSE_OFFER = "PAUSE_OFFER"
CMD_PAUSE_ACCEPT = "PAUSE_ACCEPT"
CMD_PAUSE_DECLINE = "PAUSE_DECLINE"
CMD_RESUME = "RESUME"
CMD_REMATCH = "REMATCH"
CMD_REMATCH_DECLINE = "REMATCH_DECLINE"
CMD_HISTORY = "HISTORY"
CMD_GET_GAME = "GET_GAME"
CMD_FIND_MATCH = "FIND_MATCH"
CMD_CANCEL_MATCH = "CANCEL_MATCH"
CMD_PING = "PING"

ALL_COMMANDS: frozenset[str] = frozenset(
    {
        CMD_REGISTER,
        CMD_LOGIN,
        CMD_LOGOUT,
        CMD_CHANGEPASS,
        CMD_PROFILE,
        CMD_LIST_PLAYERS,
        CMD_CREATE_ROOM,
        CMD_JOIN_ROOM,
        CMD_LEAVE_ROOM,
        CMD_LIST_ROOMS,
        CMD_CHALLENGE,
        CMD_ACCEPT,
        CMD_DECLINE,
        CMD_PLAY_BOT,
        CMD_MOVE,
        CMD_SYNC,
        CMD_RESIGN,
        CMD_DRAW_OFFER,
        CMD_DRAW_ACCEPT,
        CMD_DRAW_DECLINE,
        CMD_PAUSE_OFFER,
        CMD_PAUSE_ACCEPT,
        CMD_PAUSE_DECLINE,
        CMD_RESUME,
        CMD_REMATCH,
        CMD_REMATCH_DECLINE,
        CMD_HISTORY,
        CMD_GET_GAME,
        CMD_FIND_MATCH,
        CMD_CANCEL_MATCH,
        CMD_PING,
    }
)

EVT_STATUS_CHANGE = "STATUS_CHANGE"
EVT_ROOM_JOINED = "ROOM_JOINED"
EVT_ROOM_LEFT = "ROOM_LEFT"
EVT_CHALLENGED = "CHALLENGED"
EVT_CHALLENGE_DECLINED = "CHALLENGE_DECLINED"
EVT_CHALLENGE_EXPIRED = "CHALLENGE_EXPIRED"
EVT_GAME_START = "GAME_START"
EVT_OPP_MOVE = "OPP_MOVE"
EVT_GAME_OVER = "GAME_OVER"
EVT_DRAW_OFFERED = "DRAW_OFFERED"
EVT_DRAW_DECLINED = "DRAW_DECLINED"
EVT_PAUSE_OFFERED = "PAUSE_OFFERED"
EVT_PAUSED = "PAUSED"
EVT_RESUMED = "RESUMED"
EVT_PAUSE_DECLINED = "PAUSE_DECLINED"
EVT_REMATCH_OFFERED = "REMATCH_OFFERED"
EVT_REMATCH_DECLINED = "REMATCH_DECLINED"

ALL_EVENTS: frozenset[str] = frozenset(
    {
        EVT_STATUS_CHANGE,
        EVT_ROOM_JOINED,
        EVT_ROOM_LEFT,
        EVT_CHALLENGED,
        EVT_CHALLENGE_DECLINED,
        EVT_CHALLENGE_EXPIRED,
        EVT_GAME_START,
        EVT_OPP_MOVE,
        EVT_GAME_OVER,
        EVT_DRAW_OFFERED,
        EVT_DRAW_DECLINED,
        EVT_PAUSE_OFFERED,
        EVT_PAUSED,
        EVT_RESUMED,
        EVT_PAUSE_DECLINED,
        EVT_REMATCH_OFFERED,
        EVT_REMATCH_DECLINED,
    }
)

# ---------------------------------------------------------------------------
# 6. Error Codes, Reasons & Vietnamese User Messages
# ---------------------------------------------------------------------------

ERR_UNKNOWN_COMMAND = 100
ERR_BAD_ARGUMENTS = 101
ERR_BAD_CREDENTIALS = 102
ERR_USERNAME_TAKEN = 103
ERR_ALREADY_LOGGED_IN = 104
ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT = 105
ERR_WRONG_OLD_PASSWORD = 106
ERR_MALFORMED_JSON = 107
ERR_LINE_TOO_LONG = 108

ERR_NOT_YOUR_TURN = 201
ERR_INVALID_COLUMN = 202
ERR_COLUMN_FULL = 203

ERR_PLAYER_NOT_FOUND = 301
ERR_PLAYER_BUSY = 302
ERR_NO_SUCH_CHALLENGE = 303
ERR_CANNOT_CHALLENGE_SELF = 304

ERR_INVALID_STATE = 400
ERR_ROOM_NOT_FOUND = 401
ERR_ROOM_FULL = 402
ERR_NO_PENDING_OFFER = 403
ERR_GAME_NOT_FOUND = 404

ERR_SERVER_ERROR = 500

ERROR_REASONS: dict[int, str] = {
    ERR_UNKNOWN_COMMAND: "unknown_command",
    ERR_BAD_ARGUMENTS: "bad_arguments",
    ERR_BAD_CREDENTIALS: "bad_credentials",
    ERR_USERNAME_TAKEN: "username_taken",
    ERR_ALREADY_LOGGED_IN: "already_logged_in",
    ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT: "invalid_username_or_password_format",
    ERR_WRONG_OLD_PASSWORD: "wrong_old_password",
    ERR_MALFORMED_JSON: "malformed_json",
    ERR_LINE_TOO_LONG: "line_too_long",
    ERR_NOT_YOUR_TURN: "not_your_turn",
    ERR_INVALID_COLUMN: "invalid_column",
    ERR_COLUMN_FULL: "column_full",
    ERR_PLAYER_NOT_FOUND: "player_not_found",
    ERR_PLAYER_BUSY: "player_busy",
    ERR_NO_SUCH_CHALLENGE: "no_such_challenge",
    ERR_CANNOT_CHALLENGE_SELF: "cannot_challenge_self",
    ERR_INVALID_STATE: "invalid_state",
    ERR_ROOM_NOT_FOUND: "room_not_found",
    ERR_ROOM_FULL: "room_full",
    ERR_NO_PENDING_OFFER: "no_pending_offer",
    ERR_GAME_NOT_FOUND: "game_not_found",
    ERR_SERVER_ERROR: "server_error",
}

ERROR_MESSAGES: dict[int, str] = {
    ERR_UNKNOWN_COMMAND: "Lệnh không được máy chủ hỗ trợ.",
    ERR_BAD_ARGUMENTS: "Tham số gửi lên không hợp lệ.",
    ERR_BAD_CREDENTIALS: "Sai tên đăng nhập hoặc mật khẩu.",
    ERR_USERNAME_TAKEN: "Tên đăng nhập đã tồn tại hoặc không được phép sử dụng.",
    ERR_ALREADY_LOGGED_IN: "Tài khoản này đang đăng nhập ở nơi khác.",
    ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT: (
        "Tên đăng nhập (3–16 ký tự chữ/số/_) hoặc mật khẩu (6–32 ký tự, không khoảng trắng) không hợp lệ."
    ),
    ERR_WRONG_OLD_PASSWORD: "Mật khẩu cũ không đúng.",
    ERR_MALFORMED_JSON: "Dữ liệu giao thức không hợp lệ.",
    ERR_LINE_TOO_LONG: "Thông điệp vượt quá giới hạn 4096 byte.",
    ERR_NOT_YOUR_TURN: "Chưa đến lượt đi của bạn.",
    ERR_INVALID_COLUMN: "Cột không hợp lệ (chỉ từ 0 đến 6).",
    ERR_COLUMN_FULL: "Cột này đã đầy, hãy chọn cột khác.",
    ERR_PLAYER_NOT_FOUND: "Không tìm thấy người chơi này.",
    ERR_PLAYER_BUSY: "Người chơi đang bận trong phòng hoặc trận khác.",
    ERR_NO_SUCH_CHALLENGE: "Lời thách đấu không tồn tại hoặc đã hết hạn.",
    ERR_CANNOT_CHALLENGE_SELF: "Không thể thách đấu chính mình.",
    ERR_INVALID_STATE: "Thao tác không hợp lệ ở trạng thái hiện tại.",
    ERR_ROOM_NOT_FOUND: "Phòng không tồn tại hoặc đã đóng.",
    ERR_ROOM_FULL: "Phòng đã đủ 2 người chơi.",
    ERR_NO_PENDING_OFFER: "Không có lời đề nghị nào đang chờ phản hồi.",
    ERR_GAME_NOT_FOUND: "Không tìm thấy dữ liệu ván đấu.",
    ERR_SERVER_ERROR: "Lỗi máy chủ, vui lòng thử lại sau.",
}

# ---------------------------------------------------------------------------
# 7. Client-side Validation & Error Formatting Helpers
# ---------------------------------------------------------------------------


def is_valid_username(username: str) -> bool:
    """Return True if username matches 3..16 ASCII [A-Za-z0-9_]."""
    return isinstance(username, str) and bool(USERNAME_PATTERN.fullmatch(username))


def has_bot_prefix(username: str) -> bool:
    """Return True if username starts with reserved 'BOT_' prefix (case-insensitive)."""
    return isinstance(username, str) and username.upper().startswith("BOT_")


def is_valid_password(password: str) -> bool:
    """Return True if password is 6..32 chars with no whitespace characters."""
    if not isinstance(password, str):
        return False
    if not (PASSWORD_MIN_LEN <= len(password) <= PASSWORD_MAX_LEN):
        return False
    return not any(ch.isspace() for ch in password)


def is_valid_turn_time(turn_time: int) -> bool:
    """Return True if turn_time is 0 (unlimited) or in [5, 120] seconds."""
    if not isinstance(turn_time, int) or isinstance(turn_time, bool):
        return False
    return turn_time == 0 or (MIN_TURN_TIME_SEC <= turn_time <= MAX_TURN_TIME_SEC)


def validate_auth_input(username: str, password: str, *, is_register: bool = False) -> str | None:
    """Validate username and password on client before sending REGISTER/LOGIN.

    Returns a Vietnamese error message string if invalid, or None when valid.
    """
    if not is_valid_username(username):
        return "Tên đăng nhập phải dài 3–16 ký tự và chỉ gồm chữ cái không dấu, số hoặc dấu gạch dưới (_)."
    if is_register and has_bot_prefix(username):
        return "Tên đăng nhập không được bắt đầu bằng tiền tố hệ thống 'BOT_'."
    if not is_valid_password(password):
        return "Mật khẩu phải dài 6–32 ký tự và không được chứa khoảng trắng."
    return None


def is_known_command(cmd: str) -> bool:
    """Return True if cmd matches one of the 31 protocol client commands."""
    return isinstance(cmd, str) and cmd in ALL_COMMANDS


def opposite_color(color: str) -> str:
    """Return opposite piece color ('RED' <-> 'YELLOW'), or '' otherwise."""
    if color == COLOR_RED:
        return COLOR_YELLOW
    if color == COLOR_YELLOW:
        return COLOR_RED
    return ""


def is_bot_user(username: str) -> bool:
    """Return True if username is one of the 3 built-in system bot accounts."""
    return isinstance(username, str) and username in BOT_USERS.values()


def format_error_message(code: int | None, reason: str | None = None) -> str:
    """Map an ERR code (and optional reason fallback) to a Vietnamese message."""
    if isinstance(code, int) and not isinstance(code, bool) and code in ERROR_MESSAGES:
        return ERROR_MESSAGES[code]
    if reason:
        return f"Lỗi từ máy chủ: {reason}"
    return "Đã xảy ra lỗi không xác định."
