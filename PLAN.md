# Connect Four Online — Kế hoạch Triển khai Chi tiết & Khung Công việc 3 Thành viên (v2.1)

**Nhóm 11:**
- **Thành viên A — Trần Trung Hiếu (20235934):** Server Network (`poll()`, non-blocking TCP, NDJSON framing, deferred close), Session, Auth Handlers, Lobby, Challenge, Room, ELO Matchmaking & Routing.
- **Thành viên B — Nguyễn Đức Hoàng (20235938):** PostgreSQL Database (`libpq`), Password Hashing (`crypt_r`), Game Engine (6×7), ELO, Match Lifecycle & Bot AI (có thể phối hợp `ai_bot.c` cùng A ở M5).
- **Thành viên C — Phạm Song Hào (20235930):** Client Python (`CustomTkinter`), Network Thread & Queue, Lightweight Mock Server, Game Controls UI & Match Replay.

**Đề tài:** Xây dựng ứng dụng game đối kháng online theo lượt — **Connect Four** (bàn cờ cố định 6 hàng × 7 cột) trên giao thức **NDJSON v2.1 over TCP**.

**Tài liệu gốc & Thứ tự ưu tiên (Source of Truth — Đồng bộ Phiên bản v2.1):**
1. [`protocol_ndjson.md`](protocol_ndjson.md) — Đặc tả giao thức chuẩn v2.1 (Tiếng Việt, kèm Mục 7.1: 32 trường hợp biên `#01`–`#32`)
2. [`server_c/protocol.h`](server_c/protocol.h) — Hằng số, enum, struct, bảng mã lỗi và inline validation helpers v2.1 dùng chung
3. [`database/schema.sql`](database/schema.sql) — Lược đồ cơ sở dữ liệu PostgreSQL chuẩn
4. [`protocol_ndjson_en.md`](protocol_ndjson_en.md) — Đặc tả giao thức chuẩn v2.1 (Tiếng Anh)
5. [`PLAN.md`](PLAN.md) — Tài liệu kế hoạch kỹ thuật, hợp đồng module và lộ trình v2.1 này

> [!IMPORTANT]
> **Quy tắc bất biến:** Mọi thay đổi liên quan đến tên lệnh, tên trường JSON, mã lỗi, hoặc luồng trạng thái **bắt buộc** phải thống nhất cả 3 thành viên và cập nhật đồng thời vào `protocol_ndjson.md`, `protocol_ndjson_en.md` và `server_c/protocol.h` **trước khi sửa code**.

---

## 1. Các Quyết định Kỹ thuật Đã Chốt (v2.1)

| Hạng mục | Quyết định chuẩn | Ghi chú cài đặt |
|---|---|---|
| **Server** | C11 (`-std=c11 -Wall -Wextra`), non-blocking TCP socket, `poll()` đơn luồng, cổng `5000` | Không tạo thread mới cho mỗi client; mọi I/O, timer và đóng socket trễ (`conn->closing`) nằm trong 1 vòng lặp `poll()` |
| **JSON trong C** | Thư viện `cJSON` (`#include <cjson/cJSON.h>`, link `-lcjson`) | `Makefile` tự dò `pkg-config` cho cả Ubuntu/Debian và Arch/Fedora; **bắt buộc** `cJSON_Delete()` ở mọi đường thoát |
| **Cơ sở dữ liệu** | PostgreSQL, thư viện `libpq` (`#include <libpq-fe.h>`, link `-lpq`) | Dùng `PQexecParams` 100% (không ghép chuỗi SQL); dọn ván dở dang (`ended_at IS NULL`) lúc khởi động server |
| **Mật khẩu & Login** | Băm `crypt_r()` thuật toán SHA-512 (`$6$`) + salt 16 ký tự từ `/dev/urandom` | Link `-lcrypt`; `LOGIN` xác thực mật khẩu đúng (`ERR 102`) **trước** khi kiểm tra trùng phiên online (`ERR 104`) |
| **Client** | Python 3 + `CustomTkinter`, 1 daemon network thread + `queue.Queue` + `after(50, ...)` | Chỉ Main Tkinter Thread chạm vào widget; ghi socket bảo vệ bằng `threading.Lock` |
| **Giao thức** | NDJSON **v2.1**: 1 JSON object/dòng kết thúc `\n`, tối đa `4096` byte/dòng | Lệnh client luôn có `id >= 1`, server trả đúng 1 `OK`/`ERR` echo `id`; Push event không có `id` |
| **Đồng hồ nội bộ** | Dùng `clock_gettime(CLOCK_MONOTONIC)` cho toàn bộ bộ đếm giây & mili-giây trên server | Miễn nhiễm lỗi nhảy giờ hệ thống (NTP); chỉ cột `started_at`/`ended_at` trong DB dùng giờ thực `now()` |
| **Session & Keep-alive** | Session gắn với socket TCP. Client gửi `PING` mỗi `15s` **ngay từ lúc kết nối TCP** (`CONNECTED` → `IN_GAME`) | Server ngắt mọi socket im lặng quá `45s` (kể cả ở màn hình đăng nhập); mất mạng giữa ván = xử thua `DISCONNECT` |
| **Bàn cờ** | Cố định `6` hàng (`0`=đáy .. `5`=đỉnh) × `7` cột (`0`=trái .. `6`=phải), `RED` đi trước | `SYNC` trả 6 chuỗi từ hàng `5` xuống hàng `0`; thắng khi có 4 quân liên tiếp |
| **Chế độ chơi** | 4 chế độ: Thách đấu (`CHALLENGE`), Phòng (`CREATE_ROOM`/`JOIN_ROOM`), Tìm trận (`FIND_MATCH`), Đấu Bot (`PLAY_BOT`) | Cả 4 đều tạo bản ghi `matches` trong DB **trước** khi trả `OK` và phát `GAME_START` |
| **Turn Timer & Pause** | `turn_time` mặc định `30s` (`0` = không giới hạn, hoặc `5..120s`). Pause cần đối thủ đồng ý, tối đa `60s` | Khi `RESUME` (hoặc tự hết `60s`), cộng bù `(now - pause_start_time)` vào `turn_start_time` |
| **Bot AI & ELO** | 3 mức `EASY` (800), `MEDIUM` (1200), `HARD` (1600). `HARD` giới hạn thời gian ≤ `150–200ms` | K = 32, khởi đầu 1200. Đấu Bot áp dụng **Cách A**: $\Delta = \max(0, \text{round}(32(S-E)))$ |

---

## 2. Kiến trúc Hệ thống & Cấu trúc Thư mục Dự án

### 2.1 Sơ đồ Kiến trúc & Luồng Dữ liệu

```mermaid
flowchart LR
    subgraph Client["Client Python (Member C)"]
        UI["GUI Frames: auth, lobby, board, replay"]
        Q["recv_queue (queue.Queue)"]
        NET["network_client.py (Reader Thread + Lock Send + PING 15s from connect)"]
        UI -- "send_command (Lock)" --> NET
        NET -- "put(msg)" --> Q
        Q -- "after(50ms)" --> UI
    end

    subgraph Server["Server C - Single-threaded poll() Loop (CLOCK_MONOTONIC)"]
        MAIN["main.c (A): init, poll loop, timers, deferred-close reaper"]
        NW["network.c (A): non-blocking TCP, 4096B NDJSON framing, POLLOUT buf"]
        LB["lobby.c (A): parser, state machine, auth, challenge, room, matchmaking"]
        MT["match.c (B): DB-first match start, timer, pause, draw, resign, rematch"]
        GE["game_engine.c (B): 6x7 board, drop, 4-in-a-row, SYNC strings"]
        BOT["ai_bot.c (B / A+B): Easy/Medium/Hard (Alpha-Beta <= 150ms)"]
        ELO["elo.c (B): FIDE K=32 PvP & Bot Option A"]
        DB["database.c (B): libpq PQexecParams, PQreset, crypt_r SHA-512, tx"]

        MAIN --> NW
        NW <--> LB
        LB <--> MT
        LB --> DB
        MT --> GE
        MT --> BOT
        MT --> ELO
        MT --> DB
    end

    PG[("PostgreSQL (users, matches, match_moves)")]
    NET <-- "TCP Port 5000 (NDJSON v2.1)" --> NW
    DB <--> PG
```

### 2.2 Cấu trúc Thư mục & Quyền Sở hữu File (Strict File Ownership)

```text
Connect-Four/
├── README.md                      # (Cả nhóm) Hướng dẫn cài đặt (Ubuntu & Arch) và chạy
├── PLAN.md                        # (Cả nhóm) Tài liệu kế hoạch & hợp đồng v2.1 (tracked in git)
├── protocol_ndjson.md             # (Cả nhóm) Đặc tả giao thức chuẩn v2.1 Tiếng Việt
├── protocol_ndjson_en.md          # (Cả nhóm) Đặc tả giao thức chuẩn v2.1 Tiếng Anh
├── .gitignore
│
├── database/
│   ├── schema.sql                 # (B) Bảng users, matches, match_moves + seed 3 Bot
│   ├── db_config.env.example      # (B) Mẫu cấu hình PostgreSQL
│   └── db_config.env              # (Local, gitignored) Thông tin DB thật của từng máy
│
├── server_c/
│   ├── Makefile                   # (A+B) Hỗ trợ pkg-config đa nền tảng + check-protocol + make test
│   ├── protocol.h                 # (Cả nhóm) Header chuẩn v2.1 (~1010 dòng hằng số & inline helpers)
│   ├── main.c                     # (A) Entry point, nạp env, init, vòng lặp poll & thu dọn closing fds
│   ├── network.h / network.c      # (A) Listen/accept, pollfds, recv framing, send_buf & deferred close
│   ├── lobby.h / lobby.c          # (A) ClientSession, parse guard, auth, challenges, rooms, matchmaking
│   ├── database.h / database.c    # (B) libpq, PQreset, cleanup orphan matches, crypt_r SHA-512, CRUD & tx
│   ├── game_engine.h / .c         # (B) Logic bàn cờ 6x7 thuần túy, kiểm tra thắng/hòa, chuỗi SYNC
│   ├── elo.h / elo.c              # (B) Tính điểm ELO PvP và Bot (Cách A)
│   ├── ai_bot.h / ai_bot.c        # (B, có thể A hỗ trợ ở M5) AI 3 mức EASY, MEDIUM, HARD (<= 150-200ms)
│   ├── match.h / match.c          # (B) Quản lý ván đấu, DB-first start, MOVE, Controls, Timer, Rematch
│   └── tests/                     # (A+B) Unit test C (test_protocol.c, test_engine.c, test_elo.c, ...)
│
├── client_python/                 # (C) Toàn bộ phía Client
│   ├── requirements.txt           # customtkinter>=5.2.0
│   ├── protocol_const.py          # Hằng số giao thức v2.1 & bảng thông báo lỗi tiếng Việt
│   ├── main.py                    # App controller, chuyển màn hình, after(50) poll queue
│   ├── network_client.py          # Socket thread đọc NDJSON, pending[id], Lock ghi, PING 15s từ lúc connect
│   ├── mock_server.py             # Mock server gọn nhẹ (~150-200 dòng) phục vụ dựng UI ở M1-M2
│   ├── gui_auth.py                # Đăng nhập, Đăng ký, chọn IP:Port Server
│   ├── gui_lobby.py               # Danh sách người chơi/phòng, thách đấu, tìm trận, Bot, Profile, History
│   ├── gui_board.py               # Canvas bàn 6x7, animation thả quân, timer, Pause/Draw/Resign/Rematch
│   ├── gui_replay.py              # Xem lại ván đấu (GET_GAME): đầu/lùi/play/tiến/cuối
│   └── assets/                    # Icon, âm thanh (tùy chọn)
│
└── tests_integration/             # (A+B+C) Script Python test 11 phiên mẫu + 32 edge cases + load test
    ├── test_protocol_sessions.py
    ├── test_edge_cases.py
    └── test_load_50_clients.py
```

---

## 3. Hợp đồng Giao diện giữa các Module C (API Contracts A ↔ B — Chuẩn v2.1)

Để **A (Network/Lobby)** và **B (Engine/Match/DB)** viết code độc lập mà ghép lại biên dịch sạch và không sinh lỗi bộ nhớ hay lệch trạng thái, cả 7 header trong `server_c/` tuân thủ chính xác chữ ký hàm và quy ước dưới đây.

### 3.1 Hằng số Hệ thống & Đồng hồ Đơn điệu (`network.h` / `lobby.h` / `match.h`)

```c
#define MAX_CLIENTS         256
#define MAX_ROOMS           64
#define MAX_ACTIVE_MATCHES  128
#define SEND_BUF_INIT_CAP   16384
#define SEND_BUF_MAX_CAP    131072
```

- **Quy ước thời gian (`int64_t now`):** Mọi tham số `now` truyền vào `lobby_tick(now)`, `match_tick_timers(now)` và các handler đều lấy từ hàm `int64_t monotonic_sec(void)` sử dụng `clock_gettime(CLOCK_MONOTONIC, &ts)`.

### 3.2 Chi tiết 7 Header Cốt lõi

#### 1. Tầng Network (`network.h` — Owner: A)
- `typedef struct ClientConn ClientConn;`
- Trường bắt buộc:
  - `int fd;`
  - `char recv_buf[PROTOCOL_RECV_BUF_SIZE];`
  - `size_t recv_len;`
  - `bool discarding_oversized;`
  - `char *send_buf;`, `size_t send_len;`, `size_t send_cap;`
  - `bool close_after_flush;` *(dùng cho `LOGOUT`: gửi hết `send_buf` rồi đánh dấu `closing = true`)*
  - `bool closing;` *(cờ đóng trễ — xem quy tắc bên dưới)*
  - `int64_t last_active_time;`
  - `void *user_data;` *(trỏ tới `ClientSession *`)*
- **Quy tắc Đóng Socket Trễ (Deferred Close — Chống Use-After-Free):**
  - Các hàm `network_send_*` và mọi command handler **tuyệt đối không** gọi `close(fd)` hay giải phóng `ClientSession` ngay lập tức khi `send()` lỗi (tránh đệ quy `match_finish` → lỗi gửi → `lobby_on_disconnect` → `match_on_disconnect` → `match_finish` lần 2!).
  - Khi lỗi I/O hoặc hết timeout `45s` hoặc đã flush xong `close_after_flush`, chỉ đặt `conn->closing = true`. Cuối mỗi vòng lặp `poll()`, `main.c` mới quét các kết nối có `closing == true` để gọi `lobby_on_disconnect(conn)` và đóng socket một lần duy nhất.
- **API hàm public:**
  ```c
  int64_t monotonic_sec(void);
  bool network_init(uint16_t port);
  void network_poll_once(int timeout_ms);
  void network_reap_closing(void);
  void network_shutdown(void);

  bool network_send_line(ClientConn *conn, const char *json_str);
  bool network_send_json(ClientConn *conn, const cJSON *obj);

  /* QUY TẮC SỞ HỮU BỘ NHỚ BẤT BIẾN (TAKES OWNERSHIP):
   * network_send_ok LUÔN LUÔN chiếm quyền sở hữu extra_fields (có thể truyền NULL).
   * Hàm tự gọi cJSON_Delete(extra_fields) ở MỌI nhánh thoát (kể cả khi conn == NULL hoặc lỗi gửi).
   * Người gọi (lobby.c, match.c) TUYỆT ĐỐI KHÔNG gọi cJSON_Delete(extra_fields) sau khi truyền vào! */
  bool network_send_ok(ClientConn *conn, int64_t cmd_id, const char *cmd, cJSON *extra_fields);

  bool network_send_err(ClientConn *conn, int64_t cmd_id, bool has_id, ProtocolErrorCode code);
  void network_request_close(ClientConn *conn); /* bật close_after_flush (hoặc closing nếu send_len == 0) */
  ```

#### 2. Tầng Session & Lobby (`lobby.h` — Owner: A)
- `ClientSession` chứa:
  - `ClientConn *conn;`
  - `bool active;`
  - `int user_id;` *(lấy từ `users.id` trong PostgreSQL)*
  - `char username[USERNAME_MAX_LEN + 1];`
  - `int elo;`
  - `ClientState state;` (`CONNECTED`, `IDLE`, `IN_ROOM`, `IN_GAME`)
  - `int current_room_id;` (`0` nếu không ở phòng)
  - `int current_match_index;` (`-1` nếu không trong ván)
  - `ProtocolLobbyState lobby_state;` *(từ `protocol.h`)*
  - `ProtocolRematchState rematch;` *(từ `protocol.h` v2.1: gồm `last_opponent`, `last_color`, `last_turn_time_sec`, `rematch_available`, `rematch_offered`)*
- **API hàm `lobby.h`:**
  ```c
  void lobby_init(DBContext *db);
  void lobby_on_connect(ClientConn *conn, int64_t now);
  void lobby_on_line(ClientConn *conn, const char *line, int64_t now);
  void lobby_on_disconnect(ClientConn *conn);
  void lobby_tick(int64_t now);

  /* Callbacks duy nhất quản lý chuyển trạng thái Sảnh <-> Trận (hỗ trợ cả PvP và Bot): */
  ClientSession *lobby_find_session_by_username(const char *username);
  void lobby_on_match_started(ClientSession *red, ClientSession *yellow,
                              int match_index, int room_id);
  void lobby_on_match_ended(ClientSession *red, const char *red_name,
                            ClientSession *yellow, const char *yellow_name,
                            int room_id, int turn_time_sec);
  void lobby_broadcast_status_change(const char *username, PlayerStatus status);
  ```
  > **Quyền sở hữu chuyển trạng thái (Single Source of State Mutation):**
  > - **`lobby_on_match_started`:** Nhận `red`, `yellow` (với ván Bot, phía của Bot truyền `NULL`). Với mỗi human khác `NULL`: hủy mọi challenge liên quan (`lobby_cancel_challenges_involving`), tắt `is_searching_match`, xóa cờ `rematch`, đặt `state = CLIENT_STATE_IN_GAME`, gán `current_match_index = match_index`, nếu `room_id > 0` chuyển phòng sang `ROOM_STATUS_PLAYING`, và broadcast `STATUS_CHANGE` (`IN_GAME`).
  > - **`lobby_on_match_ended`:** Với mỗi human khác `NULL` còn kết nối: trả `state = CLIENT_STATE_IDLE`, đặt `current_match_index = -1`, xóa phòng `room_id` (nếu có) và đặt `current_room_id = 0`, lưu đầy đủ `rematch` (`last_opponent` là tên đối thủ kia kể cả `"BOT_HARD"`, `last_color` là `PIECE_RED` hoặc `PIECE_YELLOW`, `last_turn_time_sec = turn_time_sec`, `rematch_available = true`, `rematch_offered = false`), và broadcast `STATUS_CHANGE` (`IDLE`).

#### 3. Tầng Database (`database.h` — Owner: B)
```c
typedef struct pg_conn PGconn; /* forward declare để không bắt mọi file include libpq-fe.h */

typedef struct {
    PGconn *conn;
    int bot_user_ids[4]; /* index theo BotDifficulty: 1=EASY, 2=MEDIUM, 3=HARD */
} DBContext;

bool db_load_env(const char *path);
bool db_connect(DBContext *db);
bool db_ensure_connected(DBContext *db); /* kiểm tra CONNECTION_OK, nếu đứt gọi PQreset */
void db_cleanup_incomplete_matches(DBContext *db); /* gọi lúc startup: DELETE FROM matches WHERE ended_at IS NULL */
void db_close(DBContext *db);

/* Auth & Account */
ProtocolErrorCode db_create_user(DBContext *db, const char *username, const char *password);
ProtocolErrorCode db_verify_login(DBContext *db, const char *username, const char *password,
                                  int *out_user_id, int *out_elo);
ProtocolErrorCode db_change_password(DBContext *db, int user_id, const char *old_pass, const char *new_pass);
ProtocolErrorCode db_get_profile(DBContext *db, const char *username, ProtocolUserProfile *out_profile);

/* Match & Replay */
ProtocolErrorCode db_match_create(DBContext *db, int red_id, int yellow_id,
                                  int turn_time, bool is_bot_match, int *out_game_id);
ProtocolErrorCode db_match_finish(DBContext *db, int game_id,
                                  int red_id, int yellow_id, bool is_bot_match,
                                  PieceColor winner_piece, GameOverReason reason,
                                  int red_elo_delta, int yellow_elo_delta,
                                  const int *moves, int move_count);
ProtocolErrorCode db_get_history(DBContext *db, int user_id, const char *mode_filter, int limit,
                                 ProtocolHistoryEntry *out_entries, int *out_count);
ProtocolErrorCode db_get_game(DBContext *db, int game_id,
                              char *out_red, char *out_yellow,
                              PieceColor *out_winner, int *out_moves, int *out_move_count);
```

#### 4. Tầng Game Engine (`game_engine.h` — Owner: B)
```c
void engine_init_board(ProtocolBoardState *board);
bool engine_can_drop(const ProtocolBoardState *board, int col);
bool engine_drop_piece(ProtocolBoardState *board, int col, PieceColor color, int *out_row);
bool engine_check_win(const ProtocolBoardState *board, int last_row, int last_col, PieceColor color);
bool engine_is_board_full(const ProtocolBoardState *board);
void engine_board_to_strings(const ProtocolBoardState *board, char out_rows[BOARD_ROWS][BOARD_COLS + 1]);
```

#### 5. Tầng ELO (`elo.h` — Owner: B)
```c
double elo_expected(int my_elo, int opp_elo);
void elo_compute_pvp(int red_elo, int yellow_elo, PieceColor winner_piece,
                     int *out_red_delta, int *out_yellow_delta);
int elo_compute_bot(int player_elo, int bot_elo, GameResult player_result);
```

#### 6. Tầng Bot AI (`ai_bot.h` — Owner: B, hoặc A phối hợp ở M5)
```c
int bot_choose_move(const ProtocolBoardState *board, PieceColor bot_color, BotDifficulty diff);
```

#### 7. Tầng Match Lifecycle (`match.h` — Owner: B)
```c
void match_init_all(DBContext *db);

/* Quy trình tạo trận chuẩn DB-first (giải quyết triệt để xung đột OK vs ERR 500):
 * 1. Tìm slot trống trong matches[] + gọi db_match_create() lấy game_id.
 * 2. Nếu hết slot hoặc lỗi DB: nếu responder != NULL thì gửi ERR 500 (cmd_id), return false.
 *    (Mọi trạng thái sảnh, phòng chờ và lời thách đấu được giữ nguyên 100%).
 * 3. Khi đã lấy được game_id:
 *    - Nếu responder != NULL: gửi OK (cmd_id, cmd_name; nếu cmd_name là CMD_JOIN_ROOM thì đính kèm
 *      "room_id" vào OK và gửi sự kiện ROOM_JOINED cho host `red`).
 *    - Gọi lobby_on_match_started(...) để chuyển trạng thái IN_GAME ở đúng 1 nơi.
 *    - Gửi GAME_START cho người chơi (và nếu Bot cầm RED đi trước, gọi bot_choose_move + gửi OPP_MOVE).
 * Ghi chú: Khi ghép cặp tự động từ FIND_MATCH trong lobby_tick, truyền responder = NULL, cmd_id = 0, cmd_name = NULL. */
bool match_create_pvp(ClientSession *red, ClientSession *yellow,
                      int turn_time_sec, int room_id,
                      ClientSession *responder, int64_t cmd_id, const char *cmd_name,
                      int64_t now);
bool match_create_bot(ClientSession *human, BotDifficulty diff,
                      int turn_time_sec, bool human_is_red,
                      int64_t cmd_id, const char *cmd_name,
                      int64_t now);

void match_handle_command(ClientSession *sender, const char *cmd, int64_t cmd_id,
                          const cJSON *msg, int64_t now);
void match_handle_rematch(ClientSession *sender, int64_t cmd_id, int64_t now);
void match_handle_rematch_decline(ClientSession *sender, int64_t cmd_id);
void match_invalidate_rematch_on_leave_idle(ClientSession *leaver);
void match_on_disconnect(ClientSession *leaver);
void match_tick_timers(int64_t now);
```

---

## 4. Khung Kế hoạch Công việc Chi tiết cho 3 Thành viên

### 4.1 Thành viên A — Trần Trung Hiếu (20235934): Network, Session & Lobby

Phụ trách: `server_c/main.c`, `server_c/network.[hc]`, `server_c/lobby.[hc]` (và unit test framing/protocol).

| Mã việc | Module | Chi tiết kỹ thuật & Yêu cầu xử lý | Trường hợp biên & Tiêu chí nghiệm thu |
|---|---|---|---|
| **A-01** | `main.c` | • Bỏ qua `SIGPIPE` (`signal(SIGPIPE, SIG_IGN)`); bắt `SIGINT`/`SIGTERM` để thoát vòng lặp sạch sẽ.<br>• Nạp `database/db_config.env`, gọi `db_connect(&db)`, `db_cleanup_incomplete_matches(&db)`, `network_init(port)`, `lobby_init(&db)`, `match_init_all(&db)`.<br>• Vòng lặp chính: lấy `now = monotonic_sec()`, gọi `network_poll_once(250)`, `lobby_tick(now)`, `match_tick_timers(now)`, và cuối cùng gọi `network_reap_closing()` để đóng/giải phóng mọi kết nối có `conn->closing == true`. | Không crash bởi `SIGPIPE`, không Use-After-Free khi đóng kết nối lỗi, Ctrl+C giải phóng sạch (`valgrind` báo 0 definitely lost). |
| **A-02** | `network.[hc]` | • Viết `monotonic_sec()` bằng `clock_gettime(CLOCK_MONOTONIC, &ts)`.<br>• Mở listen socket TCP với `SO_REUSEADDR`, `O_NONBLOCK`, bind `INADDR_ANY:5000`, `listen(fd, 128)`.<br>• Quản lý mảng `pollfd fds[MAX_CLIENTS + 1]` và `ClientConn conns[MAX_CLIENTS]`.<br>• Khi `listen_fd` có `POLLIN`: vòng lặp `accept()` tới `EAGAIN`, đặt `O_NONBLOCK`, khởi tạo `ClientConn`, `last_active_time = now`, gọi `lobby_on_connect(conn, now)`. Nếu đầy `MAX_CLIENTS`, đóng ngay fd mới. | Chấp nhận nhiều client kết nối đồng thời trong 1 lần `poll()` mà không chặn (block). |
| **A-03** | `network.[hc]` | • **Stream Framing NDJSON (#01, #02, #03):** Khi client `POLLIN`, gọi `recv()`:<br>  - Nếu `recv == 0` hoặc lỗi khác `EAGAIN`/`EINTR` -> đặt `conn->closing = true`.<br>  - Nếu `conn->discarding_oversized`: tìm `\n` đầu tiên; chưa có thì bỏ hết byte mới; thấy `\n` thì tắt `discarding_oversized` và xử lý tiếp phần sau `\n`.<br>  - Ngược lại nối vào `recv_buf`. Mỗi khi gặp `\n` (và chưa bị `conn->closing`): kiểm tra tổng độ dài dòng (kể cả `\n`) `<= 4096`; bỏ `\r` trước `\n`; gọi `lobby_on_line(conn, line, now)`.<br>  - Nếu chưa thấy `\n` mà `recv_len >= PROTOCOL_MAX_LINE_LEN` (`4096`): gửi ngay `ERR 108` (`has_id = false`), xóa `recv_buf`, bật `discarding_oversized = true`. | Vượt qua Edge Cases `#01`, `#02`, `#03` (nửa dòng, 3 dòng dính nhau, dòng 4096B hợp lệ vs 4097B trả `ERR 108` và hồi phục ở dòng kế). |
| **A-04** | `network.[hc]` | • **Write Buffer, `POLLOUT` & Ownership:** Mỗi `ClientConn` giữ `send_buf` (khởi tạo 16KB, tự mở rộng tối đa 128KB).<br>• Khi gửi: thử `send()` ngay nếu `send_len == 0`; phần dư nối vào `send_buf` và **bật `POLLOUT`**. Khi `POLLOUT` đẩy hết `send_len == 0` **bắt buộc tắt `POLLOUT`** (nếu `close_after_flush == true` thì đặt luôn `conn->closing = true`). Nếu vượt 128KB hoặc `send()` lỗi thật -> đặt `conn->closing = true`.<br>• **`network_send_ok`:** Luôn gọi `cJSON_Delete(extra_fields)` ở mọi đường thoát (strict takes-ownership). | Không quay 100% CPU khi rảnh; không double-free / memory leak `extra_fields`; `LOGOUT` đẩy hết gói `OK` trước khi đóng socket (`#10`). |
| **A-05** | `lobby.c` | • **Parse & Pre-dispatch Guard (#04, #05, #18):**<br>  1. Cập nhật `conn->last_active_time = now`.<br>  2. `cJSON_Parse(line)`: nếu `NULL` hoặc `!cJSON_IsObject(root)` -> `ERR 107` (`id: null`).<br>  3. Kiểm tra `"id"`: phải là số nguyên (`cJSON_IsNumber` và `valuedouble == (double)valueint` trong khoảng dương). Thiếu/sai kiểu -> `ERR 107` (`id: null`). Nếu `<= 0` -> `ERR 101` (echo `id`).<br>  4. Kiểm tra `"type"`: phải là chuỗi khác rỗng -> thiếu/sai kiểu trả `ERR 107` (echo `id`).<br>  5. Gọi `!protocol_is_known_command(cmd)` -> `ERR 100 unknown_command`.<br>  6. Gọi `!protocol_is_cmd_allowed_in_state(cmd, session->state)` -> `ERR 400 invalid_state`.<br>  7. Nếu `session->state == CLIENT_STATE_IDLE` và `protocol_is_cmd_blocked_while_searching(cmd, session->lobby_state.is_searching_match)` -> `ERR 400 invalid_state`.<br>  8. Đảm bảo `cJSON_Delete(root)` ở cuối hàm. | Phân biệt chính xác `ERR 107`, `ERR 101`, `ERR 100`, `ERR 400`. Không rò rỉ `cJSON`. |
| **A-06** | `lobby.c` | • **Heartbeat & Timeout (#09):** Xử lý `PING` ở mọi trạng thái -> `network_send_ok(conn, id, CMD_PING, NULL)`.<br>• Trong `lobby_tick(now)`: duyệt mọi kết nối đang mở; nếu `now - conn->last_active_time >= PROTOCOL_TIMEOUT_SEC` (`45s`, kể cả ở `CONNECTED`) -> đặt `conn->closing = true`. | Socket im lặng `>= 45s` ở cả màn hình đăng nhập lẫn trong trận đều được ngắt sạch; nếu đang `IN_GAME` đối thủ nhận `GAME_OVER DISCONNECT`. |
| **A-07** | `lobby.c` | • **Auth & Account Handlers (#06, #07, #08, #10):**<br>  - `REGISTER` (`user`, `pass`): check kiểu string (`101`), format (`105`), `protocol_has_bot_prefix` (`103`), gọi `db_create_user` (`OK`, `103`, `500`).<br>  - `LOGIN` (`user`, `pass`): check kiểu string (`101`), format (`105`), gọi `db_verify_login` xác thực mật khẩu **trước** (`102`, `500`), **sau đó mới** kiểm tra `lobby_find_session_by_username(user) != NULL` (`104 already_logged_in`)! Gán `user_id`, `username`, `elo`, `state = CLIENT_STATE_IDLE`, trả `OK` kèm `"elo"`, broadcast `STATUS_CHANGE` (`IDLE`).<br>  - `LOGOUT`: dọn challenge/matchmaking/room/rematch/match (nếu đang `IN_GAME` gọi `match_on_disconnect`), đánh dấu đã đăng xuất để không xử lý trùng, gửi `OK`, gọi `network_request_close(conn)`, broadcast `STATUS_CHANGE` (`OFFLINE`).<br>  - `CHANGEPASS` (`old`, `new`): check format (`105`), gọi `db_change_password` (`106`, `500`).<br>  - `PROFILE` (`user` tùy chọn): gọi `db_get_profile`, trả đầy đủ thống kê PvP & vs Bot (`301`, `500`). | • Sai mật khẩu của acc đang online vẫn trả `ERR 102` (không lộ `104`).<br>• Đăng nhập `BOT_HARD` -> `102`; đăng ký `bot_test` -> `103`.<br>• `LOGIN` lần 2 cùng socket -> `400`; socket khác đúng pass -> `104`. |
| **A-08** | `lobby.c` | • **Presence & Room Handlers (#11, #12):**<br>  - `LIST_PLAYERS`: gom tối đa `40` người chơi online, ưu tiên `IDLE` -> `IN_ROOM` -> `IN_GAME`.<br>  - `lobby_broadcast_status_change`: gửi `STATUS_CHANGE` cho mọi session đang ở **`IDLE` hoặc `IN_ROOM`**. <br>  - `CREATE_ROOM` (`turn_time` mặc định 30): check `protocol_is_valid_turn_time` (`101`), hủy challenge & rematch pending, tạo phòng `WAITING`, chuyển host sang `IN_ROOM`, trả `OK` (`room_id`, `turn_time`), broadcast `STATUS_CHANGE` (`IN_ROOM`).<br>  - `JOIN_ROOM` (`room_id`): tìm phòng (`401`), check `WAITING` và `players == 1` (`402`), sau đó **gọi thẳng** `match_create_pvp(host, guest, room->turn_time, room_id, guest, id, CMD_JOIN_ROOM, now)` (không gửi `OK` hay đổi state trước để an toàn nếu DB lỗi `500`!).<br>  - `LEAVE_ROOM`: xóa phòng `WAITING` của host, đưa về `IDLE`, trả `OK`, broadcast `STATUS_CHANGE` (`IDLE`).<br>  - `LIST_ROOMS`: trả tối đa `40` phòng (`room_id`, `host`, `players`, `status`, `turn_time`). | Nếu DB lỗi lúc `JOIN_ROOM`, khách nhận `ERR 500` và chủ phòng vẫn ở `WAITING` bình thường (`#31`). Phòng tự xóa khi hết ván hoặc host thoát. |
| **A-09** | `lobby.c` | • **Challenge System (#13, #14, #15, #16, #17):**<br>  - `CHALLENGE` (`user`, `turn_time` mặc định 30): check `turn_time` (`101`), tự thách đấu (`304`), đang giữ outgoing challenge (`400`), tìm target (`301`). Kiểm tra `protocol_is_cross_challenge`: nếu chéo -> hủy challenge của target, gửi `CHALLENGE_EXPIRED` cho target, trả `ERR 400` cho sender! Kiểm tra target `state != IDLE` hoặc `is_searching_match` (`302`). Lưu outgoing challenge + `now`, trả `OK`, gửi `CHALLENGED` cho target.<br>  - `ACCEPT` (`user`): kiểm tra có lời mời từ `user` đang ở `IDLE` gửi tới mình (`303`), sau đó **gọi thẳng** `match_create_pvp(challenger, accepter, turn_time, 0, accepter, id, CMD_ACCEPT, now)` (việc xóa challenge & đổi `IN_GAME` diễn ra trong `lobby_on_match_started` sau khi tạo DB thành công).<br>  - `DECLINE` (`user`): check có lời mời từ `user` (`303`), xóa cờ challenge, trả `OK`, gửi `CHALLENGE_DECLINED` cho `user`.<br>  - Trong `lobby_tick(now)`: challenge quá `30s` -> xóa cờ, gửi `CHALLENGE_EXPIRED` cho cả 2 phía. | Xử lý chuẩn tự thách đấu, thách đấu người bận/tìm trận, thách đấu chéo, timeout `30s`, và lỗi DB `500` khi `ACCEPT`. |
| **A-10** | `lobby.c` | • **Matchmaking, PLAY_BOT & History/Game Routing (#18, #30):**<br>  - `FIND_MATCH`: hủy challenge & rematch pending, bật `is_searching_match = true`, `search_start_time = now`, trả `OK`.<br>  - `CANCEL_MATCH`: tắt `is_searching_match = false`, trả `OK`.<br>  - Trong `lobby_tick(now)`: nới biên ELO `window(wait) = (wait >= 25) ? 9999 : 100 + (wait / 5) * 100`; ghép cặp chênh ELO nhỏ nhất thỏa `|elo1 - elo2| <= max(w1, w2)` bằng `match_create_pvp(p1, p2, 30, 0, NULL, 0, NULL, now)`.<br>  - `PLAY_BOT` (`difficulty`, `turn_time` mặc định 30): validate `difficulty` (`EASY`/`MEDIUM`/`HARD`) và `turn_time` (`101`), gọi `match_create_bot(session, diff, turn_time, true, id, CMD_PLAY_BOT, now)`.<br>  - Chuyển tiếp các lệnh `IN_GAME` sang `match_handle_command`, `REMATCH` / `REMATCH_DECLINE` sang `match_handle_rematch*`.<br>  - `HISTORY` (`limit` `1..30` mặc định 20, `mode` `"PVP"`/`"BOT"`/omitted -> sai trả `101`) & `GET_GAME` (`game_id > 0` -> `101`/`404`/`500`): gọi `database.c` và trả `OK`. | Khóa lệnh sảnh khi đang tìm trận (`#18`), lọc đúng `HISTORY` 2 chế độ, routing sạch sẽ sang `match.c` và `database.c`. |
| **A-11** | `lobby.c` | • **Disconnect Cleanup (`lobby_on_disconnect`):** Đảm bảo idempotent (an toàn nếu đã dọn lúc `LOGOUT`):<br>  1. `lobby_cancel_challenges_involving(session)`<br>  2. Tắt `is_searching_match`<br>  3. `match_invalidate_rematch_on_leave_idle(session)`<br>  4. Nếu `IN_ROOM`: xóa phòng chờ của host<br>  5. Nếu `IN_GAME`: gọi `match_on_disconnect(session)`<br>  6. Nếu đã đăng nhập: broadcast `STATUS_CHANGE` (`OFFLINE`)<br>  7. Giải phóng slot `ClientSession`. | Không bao giờ để lại ghost session gây kẹt `ERR 104` sau khi rớt mạng. |

---

### 4.2 Thành viên B — Nguyễn Đức Hoàng (20235938): Database, Engine, ELO, Match Lifecycle & Bot AI

Phụ trách: `database/schema.sql`, `server_c/database.[hc]`, `server_c/game_engine.[hc]`, `server_c/elo.[hc]`, `server_c/match.[hc]`, `server_c/ai_bot.[hc]` *(lưu ý: ở M5, A có thể cùng code hoặc nhận viết `ai_bot.c` để chia tải với B)*.

| Mã việc | Module | Chi tiết kỹ thuật & Yêu cầu xử lý | Trường hợp biên & Tiêu chí nghiệm thu |
|---|---|---|---|
| **B-01** | `database/` | • Sử dụng [`database/schema.sql`](database/schema.sql) (bảng `users`, `matches`, `match_moves`, seed 3 Bot `BOT_EASY`/`BOT_MEDIUM`/`BOT_HARD`, 2 index lịch sử).<br>• Viết `db_load_env("database/db_config.env")` đọc `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE` (ưu tiên biến môi trường hệ thống nếu đã set). | Chạy `psql -d connect_four -f database/schema.sql` thành công và idempotent khi chạy lại. |
| **B-02** | `database.[hc]` | • Kết nối `PQconnectdbParams` / conninfo; `db_ensure_connected(db)` kiểm tra `CONNECTION_OK`, nếu đứt gọi `PQreset(db->conn)`.<br>• Viết `db_cleanup_incomplete_matches(db)`: thực thi `DELETE FROM matches WHERE ended_at IS NULL` lúc server khởi động.<br>• Truy vấn lưu ID của `BOT_EASY`, `BOT_MEDIUM`, `BOT_HARD` vào `db->bot_user_ids[1..3]`. | Mọi truy vấn dùng `PQexecParams`, giải phóng `PQclear(res)` ở mọi nhánh. Tự hồi phục khi PostgreSQL khởi động lại. |
| **B-03** | `database.[hc]` | • **Crypto & Auth SQL (#06, #07, #08):**<br>  - `crypto_hash_password`: đọc 16 byte từ `/dev/urandom`, ánh xạ bảng chữ cái `./0-9A-Za-z`, tạo salt `"$6$<16chars>$"`, gọi `crypt_r(pass, salt, &data)`.<br>  - `crypto_verify_password`: gọi `crypt_r(input, stored_hash, &data)` và so sánh constant-time.<br>  - `db_create_user`: `INSERT INTO users`; bắt mã SQLSTATE `"23505"` trả `ERR_USERNAME_TAKEN` (`103`).<br>  - `db_verify_login`: từ chối `ERR_BAD_CREDENTIALS` (`102`) nếu không có dòng, `is_bot == 't'`, `password_hash IS NULL`, hoặc sai mật khẩu.<br>  - `db_change_password`: kiểm tra mật khẩu cũ (`106`), băm mật khẩu mới và `UPDATE`. | Mật khẩu lưu dạng `$6$...`. Tuyệt đối không thể đăng nhập vào tài khoản `BOT_*`. |
| **B-04** | `database.[hc]` | • **Profile, Match Persistence & Replay SQL (#30, #31, #32):**<br>  - `db_get_profile`: lấy thống kê PvP & vs Bot theo `username` (`ERR 301` nếu không có).<br>  - `db_match_create`: `INSERT INTO matches (red_id, yellow_id, turn_time, is_bot_match) VALUES ($1, $2, $3, $4) RETURNING id`.<br>  - `db_match_finish`: chạy trong 1 transaction `BEGIN` ... `COMMIT` (nếu bất kỳ câu lệnh nào lỗi -> `ROLLBACK`, thử `PQreset`, trả `ERR_SERVER_ERROR`):<br>    1) `UPDATE matches SET winner=$2, reason=$3, red_elo_delta=$4, yellow_elo_delta=$5, ended_at=now() WHERE id=$1`<br>    2) Insert tuần tự mảng nước đi vào `match_moves`<br>    3) Cập nhật `elo` và `wins/losses/draws` (hoặc `bot_wins/bot_losses/bot_draws` cho người chơi nếu `is_bot_match`, không sửa dòng của Bot).<br>  - `db_get_history` (chỉ lấy `ended_at IS NOT NULL`, hỗ trợ lọc `"PVP"` / `"BOT"`) & `db_get_game` (chỉ lấy ván có `ended_at IS NOT NULL`, không có trả `ERR 404`). | Nhất quán dữ liệu 100% trong transaction; ván chưa kết thúc không bao giờ lọt vào `HISTORY` hay `GET_GAME`. |
| **B-05** | `game_engine.[hc]` | • **Pure Connect Four Logic (6×7):**<br>  - `engine_init_board`, `engine_can_drop`, `engine_drop_piece` (`row = 0` đáy .. `5` đỉnh).<br>  - `engine_check_win`: đếm 2 chiều trên 4 vector `(0,1)`, `(1,0)`, `(1,1)`, `(1,-1)` từ ô vừa thả (`1 + pos + neg >= 4`).<br>  - `engine_is_board_full`: kiểm tra hàng đỉnh `row = 5` đã kín cả 7 cột.<br>  - `engine_board_to_strings`: xuất `out_rows[0]` là **hàng 5 (đỉnh)** xuống `out_rows[5]` là **hàng 0 (đáy)**. | Pass 100% unit test: thắng ngang/dọc/2 chéo/góc biên, hòa 42 nước, thả cột đầy trả `false`. |
| **B-06** | `elo.[hc]` | • `elo_expected`: `1.0 / (1.0 + pow(10.0, (opp_elo - my_elo) / 400.0))`.<br>• `elo_compute_pvp`: `K = 32`, dùng `(int)llround(32.0 * (S - E))` tính từ ELO trước trận.<br>• `elo_compute_bot`: `raw = (int)llround(32.0 * (S - E))`, trả `(raw < 0) ? 0 : raw` (**Cách A**: không trừ điểm). | Khớp chính xác: 1200 vs 1200 thắng `+16/-16`; 1200 vs `BOT_EASY` (800) thắng `+3`, thua `0`; 1200 vs `BOT_HARD` (1600) thắng `+29`, hòa `+13`, thua `0`. |
| **B-07** | `ai_bot.[hc]` | • **Bot AI 3 mức độ (≤ 150–200ms, độc lập 100% trên `ProtocolBoardState`):**<br>  - **EASY:** thắng ngay 1 nước -> chặn địch thắng 1 nước -> ngẫu nhiên ưu tiên cột giữa.<br>  - **MEDIUM:** Minimax + Alpha-Beta độ sâu 4 (~15% chọn nước tốt thứ 2 nếu không nguy cấp).<br>  - **HARD:** Iterative Deepening (độ sâu 1 -> 7..8) + Alpha-Beta + thứ tự duyệt cột `{3, 2, 4, 1, 5, 0, 6}` + kiểm tra `CLOCK_MONOTONIC` dừng ngay khi chạm `150ms`. | Đánh thắng người chơi trung bình và **không bao giờ giữ vòng lặp `poll()` quá 200ms/nước**. *(Có thể chuyển giao cho A code ở M5 nếu B đang bận).* |
| **B-08** | `match.[hc]` | • **Quản lý Ván đấu, Controls, Timer, Rematch & Xử lý lỗi DB (#19 – #32):**<br>  - **`match_create_pvp` / `match_create_bot` (DB-first):** Kiểm tra slot trống + gọi `db_match_create` lấy `game_id` trước; nếu lỗi -> gửi `ERR 500` cho `responder` và `return false` (`#31`). Khi thành công -> gửi `OK` (nếu `JOIN_ROOM` kèm `"room_id"` + gửi `ROOM_JOINED` cho host) -> gọi `lobby_on_match_started` -> gửi `GAME_START` (nếu Bot cầm `RED`, tính và gửi ngay `OPP_MOVE` nước đầu `#28`).<br>  - **`handle_move` (#19, #20):** Kiểm tra đúng thứ tự `is_paused` (`400`) -> sai lượt (`201`) -> sai kiểu `col` (`101`) -> ngoài `0..6` (`202`) -> cột đầy (`203`). Hợp lệ -> thả quân, `protocol_controls_on_valid_move(&m->ctrl, now)`, gửi `OK` (`col`, `row`) cho người đi **trước**, `OPP_MOVE` cho đối thủ, rồi mới check kết thúc ván (hoặc cho Bot đáp trả).<br>  - **Controls (#24, #25):** `SYNC`, `RESIGN`, `DRAW_*` (chặn khi Bot/paused/trùng), `PAUSE_*`/`RESUME` (Bot tự đồng ý `PAUSED`, tự `RESUMED` sau `60s`, bù giờ `protocol_controls_on_resume`).<br>  - **`match_finish` & Dự phòng lỗi DB (#32):** Tính ELO, gọi `db_match_finish`. Nếu DB thành công: cộng `elo_delta` vào `session->elo`. **Nếu DB lỗi:** log lỗi, ép `elo_delta = 0` (`new_elo` giữ nguyên), và **vẫn gọi `lobby_on_match_ended` + gửi `GAME_OVER`** để giải phóng người chơi về `IDLE` an toàn.<br>  - **`REMATCH` (#27, #28, #29):** Dùng `rematch.last_color` (`protocol_opposite_color`) và `rematch.last_turn_time_sec` để tạo ván mới chuẩn xác. | Vượt qua toàn bộ 11 phiên mẫu và các trường hợp biên `#19` – `#32` trong `protocol_ndjson.md` Mục 7.1. |

---

### 4.3 Thành viên C — Phạm Song Hào (20235930): Client GUI (CustomTkinter), Network Thread & Replay

Phụ trách: Toàn bộ thư mục `client_python/`.

| Mã việc | Module | Chi tiết kỹ thuật & Yêu cầu xử lý | Trường hợp biên & Tiêu chí nghiệm thu |
|---|---|---|---|
| **C-01** | `requirements.txt` & `protocol_const.py` | • Khai báo `customtkinter>=5.2.0` trong `requirements.txt`.<br>• Tạo `protocol_const.py` đồng bộ toàn bộ hằng số v2.1 từ `protocol.h` và bảng thông báo lỗi tiếng Việt thân thiện cho mã `100`..`500`. | Cài đặt nhanh qua `pip install -r requirements.txt`; không hard-code chuỗi magic rải rác. |
| **C-02** | `network_client.py` | • **Thread mạng, Hàng đợi & Pre-login Keep-alive (#09):**<br>  - `connect(host, port)`: mở TCP socket (timeout connect 5s, sau đó blocking cho daemon reader thread).<br>  - **Reader Thread:** đọc `recv(4096)`, nối buffer `bytes`, tách theo `\n` (bỏ `\r`), `json.loads()`, đẩy vào `recv_queue`. Khi EOF/lỗi -> đẩy `{"_internal": "DISCONNECTED"}`.<br>  - **Thread-safe Send:** `threading.Lock()` + `id` tăng dần từ `1`, lưu callback vào `pending[cmd_id]`.<br>  - **Heartbeat `PING` ngay từ lúc kết nối:** Bắt đầu chu kỳ gửi `PING` mỗi `15s` **ngay khi socket vừa `connect()` thành công** (kể cả khi đang đứng ở màn hình Đăng nhập/Đăng ký `CONNECTED`) cho tới khi đóng kết nối! | Không bao giờ bị server cắt kết nối sau `45s` khi người dùng nhập tài khoản chậm ở màn hình Login; không xen kẽ byte giữa `PING` và `MOVE`. |
| **C-03** | `mock_server.py` | • **Mock Server Gọn Nhẹ cho M1–M2 (~150–200 dòng):**<br>  - Chỉ cần giả lập vừa đủ luồng cơ bản: `PING`, `REGISTER`/`LOGIN`, `LIST_PLAYERS` tĩnh, `CHALLENGE`/`ACCEPT` tự đồng ý, trả nước đi cột ngẫu nhiên khi nhận `MOVE` + phát `GAME_OVER` mẫu, và trả dữ liệu mẫu cho `HISTORY`/`GET_GAME`.<br>  - **Không viết lại toàn bộ logic phức tạp** (Pause bù giờ, Matchmaking ELO, Minimax...); từ cuối M2 trở đi Client test trực tiếp trên Server C thật của A & B. | Tiết kiệm thời gian cho C tập trung làm đẹp UX/UI, vẫn đủ test độc lập mọi màn hình từ ngày đầu. |
| **C-04** | `main.py` | • **App Shell & Event Dispatcher:**<br>  - Quản lý `App(ctk.CTk)` và 4 khung màn hình (`gui_auth`, `gui_lobby`, `gui_board`, `gui_replay`).<br>  - Vòng lặp `after(50, self._poll_queue)` rút message từ `recv_queue`: xử lý `DISCONNECTED`, tra `pending[id]` cho `OK`/`ERR`, và đẩy các push event vào `on_server_event(msg)` của màn hình hiện tại. | Không chặn Main Thread; ghép phản hồi theo `id` nên không bao giờ nhầm khi sự kiện `CHALLENGED` hoặc `STATUS_CHANGE` chen ngang (`8.7`). |
| **C-05** | `gui_auth.py` | • Form nhập `Host` (`127.0.0.1`), `Port` (`5000`), chuyển đổi **Đăng nhập (`LOGIN`)** / **Đăng ký (`REGISTER`)**.<br>• Mở kết nối TCP khi cần (hoặc giữ kết nối kèm `PING` 15s), kiểm tra định dạng username/password ngay trên client trước khi gửi, khóa nút bấm trong lúc đợi phản hồi. | Hiển thị rõ lỗi `102`, `103`, `104`, `105`, `500` và lỗi không kết nối được server. |
| **C-06** | `gui_lobby.py` | • **Header:** `username`, `ELO`, nút **Hồ sơ (`PROFILE`)**, **Đổi mật khẩu (`CHANGEPASS`)**, **Đăng xuất (`LOGOUT`)**.<br>• **Bảng Người chơi Online (`LIST_PLAYERS` + `STATUS_CHANGE`):** nút Làm mới + nút **Thách đấu (`CHALLENGE`)** kèm chọn `turn_time` (`0`, `15`, `30`, `60`, `120`). Popup nhận `CHALLENGED` đếm ngược `30s` (`ACCEPT` / `DECLINE`), tự đóng khi `CHALLENGE_EXPIRED`.<br>• **Lịch sử (`HISTORY`) & Hồ sơ:** Hiển thị thống kê và danh sách ván (hỗ trợ 2 tab **PvP** và **vs Bot** ở M5) kèm nút **Xem lại (`Replay`)**.<br>• **Khu Tính năng Mở rộng (bật đầy đủ ở M5):** Phòng chờ (`LIST_ROOMS`, `CREATE_ROOM`, `JOIN_ROOM`, `LEAVE_ROOM`), Tìm trận ELO (`FIND_MATCH`/`CANCEL_MATCH` — tự khóa các nút khác khi đang tìm `#18`), và Đấu với Bot (`EASY`/`MEDIUM`/`HARD`). | Phản hồi mượt với mọi push event ở sảnh; khóa đúng các nút thao tác khi đang `FIND_MATCH` hoặc `IN_ROOM`. |
| **C-07** | `gui_board.py` | • **Canvas Bàn cờ 6×7:** Ánh xạ chuẩn `canvas_row = 5 - server_row` (`row = 0` ở đáy!); hiệu ứng hover cột, animation rơi quân sau khi nhận `OK` / `OPP_MOVE`, highlight nước mới nhất và 4 quân thắng.<br>• **Thông tin & Đồng hồ:** Tên 2 bên, màu quân, lượt đi, đồng hồ đếm ngược `turn_time` (đóng băng khi `PAUSED`, chạy tiếp khi `RESUMED`).<br>• **Controls:** **Đầu hàng (`RESIGN`)**, **Xin hòa (`DRAW_*`)** (ẩn/khóa khi đấu Bot hoặc đang `PAUSED`), **Tạm dừng (`PAUSE_*` / `RESUME`)** với overlay 60s, nút **Đồng bộ (`SYNC`)**.<br>• **Kết thúc (`GAME_OVER`) & Rematch:** Hiện kết quả, lý do, `elo_delta`, `new_elo`; nút **Đấu lại (`REMATCH`)**, **Về sảnh** (tự gửi `REMATCH_DECLINE` nếu đối thủ đang mời), **Xem lại ván**. Hỗ trợ mượt trường hợp `REMATCH` với Bot mà Bot đi trước (`first: false`). | Không lật ngược bàn cờ; không gửi đúp `MOVE` khi đang chờ `OK`; không treo màn hình chờ nếu đối thủ thoát lúc chờ `REMATCH` (`#29`). |
| **C-08** | `gui_replay.py` | • Gọi `GET_GAME`, vẽ bàn cờ 6×7 chỉ đọc, hiển thị `RED vs YELLOW — Kết quả`, bộ đếm `"Nước k / tổng"`.<br>• Điều khiển tua: `|<` (Về đầu), `<` (Lùi 1), `Play / Pause` (`600ms`/nước bằng `after`), `>` (Tiến 1), `>|` (Đến cuối), `Đóng`. | Tua xuôi/ngược chính xác từng nước đi cho cả ván PvP và ván vs Bot. |

---

## 5. Bảy Quy tắc Giao cắt Sống còn khi Ghép Code (Integration Checklist)

1. **DB-First khi bắt đầu mọi trận đấu (`#31`):** Không bao giờ gửi `OK` hay đổi `state = IN_GAME` trước khi `db_match_create` trả về `game_id`. Nếu DB lỗi → trả `ERR 500`, giữ nguyên sảnh/phòng/thách đấu. Nếu DB thành công → `OK` → `lobby_on_match_started` → `GAME_START`.
2. **Quyền sở hữu bộ nhớ `network_send_ok`:** `network_send_ok` **luôn tự gọi `cJSON_Delete(extra_fields)`** ở mọi nhánh thoát. Người gọi (`lobby.c`, `match.c`) truyền `extra` vào xong tuyệt đối không xóa lại lần nữa.
3. **Đóng Socket Trễ (`conn->closing`):** Mọi lỗi `recv`/`send`, timeout `45s`, hoặc hoàn tất flush `LOGOUT` chỉ gán `conn->closing = true`. Duy nhất `network_reap_closing()` ở cuối vòng `poll()` được đóng fd và gọi `lobby_on_disconnect`.
4. **Thứ tự gửi tin khi kết thúc ván hoặc Rematch với Bot (`#20`, `#28`):**
   - Nước `MOVE` kết thúc ván: `OK` (người đi) → `OPP_MOVE` (đối thủ) → `GAME_OVER` (cả hai).
   - `REMATCH` với Bot khi Bot đổi sang cầm `RED`: `OK` (`REMATCH`) → `GAME_START` (`color: "YELLOW"`, `first: false`) → `OPP_MOVE` (nước mở màn của Bot).
5. **Thứ tự 5 bước kiểm tra lỗi `MOVE` (`#19`):** `is_paused` (`400`) → sai lượt (`201`) → sai kiểu `col` (`101`) → ngoài `0..6` (`202`) → cột đầy (`203`). Bất kỳ lỗi nào cũng giữ nguyên bàn cờ, đồng hồ và các lời mời hòa/pause.
6. **Hệ tọa độ hàng `0..5`:** Trong mảng C `grid[row][col]`, `row = 0` là **đáy**, `row = 5` là **đỉnh**. Trong mảng `SYNC`, `board[0]` là **hàng 5 (đỉnh)**, `board[5]` là **hàng 0 (đáy)**. Trên Canvas Python, `canvas_row = 5 - server_row`.
7. **Dọn sạch lời mời khi rời `IDLE` (`#17`, `#29`):** Mọi hành động rời `IDLE` hoặc bật `FIND_MATCH` đều phải hủy đồng thời cả challenge (`CHALLENGE_EXPIRED`) lẫn rematch đang chờ (`REMATCH_DECLINED`).

---

## 6. Lộ trình Thực hiện Ưu tiên Điểm Chấm Cốt lõi Trước (Milestones M0 – M7)

> **Chiến lược thực thi thông minh:** Toàn bộ các hạng mục chấm điểm bắt buộc (27 điểm cơ bản: Network, Auth, Danh sách người chơi, Thách đấu 1v1, Bàn cờ, Lưu DB, ELO, Đầu hàng/Xin hòa, Đấu lại, Lịch sử & Replay) được dồn lên hoàn thành dứt điểm ở **M0 → M4 (Core Graded MVP)**. Toàn bộ tính năng nâng cao (Bot AI 3 mức, Đồng hồ/Pause bù giờ, Matchmaking ELO, Phòng chờ) được gom vào **M5** để không bao giờ làm chậm tiến độ sản phẩm chạy được!

### Giai đoạn M0 — Khởi tạo 7 Header C & Môi trường Chuẩn (1–2 ngày)
- **A + B:** Tạo đủ 7 file `.h` (`network.h`, `lobby.h`, `database.h`, `game_engine.h`, `elo.h`, `ai_bot.h`, `match.h`) theo đúng chữ ký Mục 3.2; cài đặt PostgreSQL + nạp `database/schema.sql`.
- **C:** Khởi tạo `client_python/requirements.txt`, `protocol_const.py` và khung thư mục `client_python/`.
- **Mốc nghiệm thu M0:** `make check-protocol` pass; `psql -d connect_four -f database/schema.sql` có sẵn 3 tài khoản `BOT_*`; Python mở được cửa sổ `CustomTkinter` trống.

### Giai đoạn M1 — Hạ tầng Network C, Database Auth & Khung Client
- **A (Hiếu):** `A-01` → `A-06` (`main.c`, `network.[hc]`, NDJSON framing `4096B`, write buffer `POLLOUT`, deferred close `closing`, parse guard `100`/`107`/`400`, `PING` & timeout `45s`).
- **B (Hoàng):** `B-01`, `B-02`, `B-03` (`database.c`: nạp env, `PQreset`, `db_cleanup_incomplete_matches`, băm SHA-512 `crypt_r`, `db_create_user`, `db_verify_login`, `db_change_password`).
- **C (Hào):** `C-01` → `C-05` (`network_client.py` có `PING` 15s ngay từ lúc connect, `mock_server.py` gọn nhẹ ~150 dòng, `main.py`, `gui_auth.py`).
- **Mốc nghiệm thu M1:** Dùng `nc localhost 5000` test tách dòng, dính dòng, dòng `4097` byte (`ERR 108`), JSON hỏng (`ERR 107`) không leak bộ nhớ; `gui_auth.py` đăng nhập mượt vào `mock_server.py`.

### Giai đoạn M2 — Auth Thật, Danh sách Người chơi, Thách đấu & Engine 6×7
- **A (Hiếu):** `A-07` (Auth gắn `database.c`, kiểm tra pass trước `ERR 104`), phần `LIST_PLAYERS` + `STATUS_CHANGE` của `A-08`, và **Hệ thống Thách đấu `A-09`** (`CHALLENGE`, `ACCEPT`, `DECLINE`, `CHALLENGE_EXPIRED` 30s).
- **B (Hoàng):** `B-05` (`game_engine.c` + unit test `test_engine.c`), `B-06` (`elo.c` + unit test `test_elo.c`).
- **C (Hào):** `C-06` phần cốt lõi của `gui_lobby.py` (danh sách online realtime, nút Thách đấu, popup nhận lời mời 30s, Profile cơ bản).
- **Mốc nghiệm thu M2 (Tích hợp lần 1 — Auth & Sảnh thật):** 2 cửa sổ GUI Python kết nối **Server C + PostgreSQL thật** → Đăng ký, Đăng nhập (test chặn trùng `104`), thấy nhau trên sảnh, gửi `CHALLENGE` / `DECLINE` thành công; `make test` pass toàn bộ unit test Engine & ELO.

### Giai đoạn M3 — Vòng đời Ván đấu 1v1 PvP Trọn vẹn & Bàn cờ GUI
- **A (Hiếu):** Định tuyến lệnh `IN_GAME` sang `match.c` và hoàn thiện dọn dẹp rớt mạng `A-11` (`lobby_on_disconnect`).
- **B (Hoàng):** `B-04` (`db_match_create`, `db_match_finish`, `db_get_profile`) và phần lõi `B-08` (`match_create_pvp` theo chuẩn DB-first, `MOVE`, `OPP_MOVE`, `SYNC`, `GAME_OVER`, cập nhật ELO PvP, xử thua `DISCONNECT`).
- **C (Hào):** Phần lõi `C-07` (`gui_board.py`: vẽ 6×7 theo `5 - row`, hiệu ứng thả quân, hiển thị lượt đi và popup `GAME_OVER` kèm `elo_delta`).
- **Mốc nghiệm thu M3 (Tích hợp lần 2 — Chơi trọn 1 ván PvP):** 2 người chơi thách đấu trên GUI Python → đánh hết ván thắng/hòa (hoặc tắt ngang cửa sổ test `DISCONNECT`) → DB lưu đủ `matches` + `match_moves`, ELO cập nhật chuẩn xác!

### Giai đoạn M4 — Đầu hàng, Xin hòa, Rematch, Lịch sử & Replay (HOÀN THÀNH MVP CHẤM ĐIỂM — 27 ĐIỂM)
- **A (Hiếu):** Phần `HISTORY` & `GET_GAME` của `A-10`, rà soát toàn bộ luồng dọn trạng thái khi rời `IDLE`.
- **B (Hoàng):** `B-04` (`db_get_history`, `db_get_game`) và hoàn thiện phần PvP của `B-08` (`RESIGN`, `DRAW_OFFER`/`ACCEPT`/`DECLINE`, `REMATCH`/`REMATCH_DECLINE` đổi màu `RED` ↔ `YELLOW`).
- **C (Hào):** Nút Đầu hàng, Xin hòa, Đấu lại trên `gui_board.py`; bảng Lịch sử trên `gui_lobby.py`; màn hình `C-08` (`gui_replay.py` tua từng nước).
- **Mốc nghiệm thu M4 (Core Graded MVP Complete):** Kịch bản demo khép kín chạy 100% trên Server C thật: Đăng ký → Thách đấu → Thắng ván 1 → Đấu lại đổi màu → Xin hòa/Đầu hàng ván 2 → Mở Lịch sử xem Replay ván 1 từng nước một!

### Giai đoạn M5 — Các Tính năng Nâng cao (+2..10 Điểm Thưởng)
*Thứ tự ưu tiên điểm thưởng trên công sức: **Bot AI → Turn Timer & Pause/Resume → ELO Matchmaking → Phòng chờ**.*
- **Bot AI 3 cấp độ (`PLAY_BOT`):** `B-07` (`ai_bot.c` — A có thể code cùng hoặc nhận viết module này để giảm tải cho B), gắn `match_create_bot`, ELO Cách A không trừ điểm (`#26`), Bot Rematch đi nước đầu khi cầm `RED` (`#28`), tách 2 tab `PvP` / `vs Bot` trên GUI.
- **Đồng hồ lượt & Tạm dừng (`turn_time`, `PAUSE_*`, `RESUME`):** Kích hoạt kiểm tra `TIMEOUT` và đóng băng/bù giờ `60s` trong `match_tick_timers` + đồng hồ đếm ngược & overlay Pause trên `gui_board.py`.
- **Ghép trận tự động theo ELO (`FIND_MATCH` / `CANCEL_MATCH`):** Nới biên ELO trong `lobby_tick` (`A-10`) + khóa nút sảnh khi đang tìm trận trên `gui_lobby.py` (`#18`).
- **Phòng chờ (`CREATE_ROOM` / `JOIN_ROOM` / `LEAVE_ROOM` / `LIST_ROOMS`):** Hoàn thiện phần phòng chờ của `A-08` và bảng phòng trên `gui_lobby.py`.

### Giai đoạn M6 — Kiểm thử Tự động Toàn diện, Valgrind & Feature Freeze
- **A + B + C:** Hoàn thiện `server_c/tests/` và `tests_integration/` (`test_protocol_sessions.py` cho 11 phiên mẫu, `test_edge_cases.py` cho đủ 32 trường hợp biên `#01`–`#32`, `test_load_50_clients.py`).
- Chạy `valgrind --leak-check=full --show-leak-kinds=all ./connect4_server` qua toàn bộ kịch bản test → đảm bảo **0 memory leak, 0 invalid read/write**.
- Kiểm thử thực tế 2–3 máy qua mạng LAN.

### Giai đoạn M7 — Báo cáo Kỹ thuật, Slide Bảo vệ & Video Demo
- Cập nhật `README.md`, hoàn thiện báo cáo `Group11.docx` và slide thuyết trình (kiến trúc `poll()` đơn luồng, NDJSON framing, DB-first transaction, Minimax Alpha-Beta, các giới hạn thiết kế chủ đích).
- Quay video demo dự phòng và chuẩn bị kịch bản demo trực tiếp.

---

## 7. Kế hoạch Kiểm thử Toàn diện (Testing & QA Matrix)

| Cấp độ | Thành phần / Kịch bản cần test | Cách thực hiện & Công cụ | Owner |
|---|---|---|---|
| **Unit Test (C)** | • `protocol.h`: kiểm tra `protocol_is_known_command`, state matrix, validators, `ProtocolRematchState`.<br>• `game_engine`: thắng ngang, dọc, 2 đường chéo, biên bàn cờ, hòa 42 nước, cột đầy, xuất 6 chuỗi `SYNC` từ hàng 5 xuống 0.<br>• `elo`: công thức PvP K=32 và Bot Cách A.<br>• `ai_bot`: thắng ngay 1 nước, chặn địch 1 nước, benchmark `HARD` ≤ `200ms`.<br>• `network` framing: tách gói, dính gói, `\r\n`, dòng 4096B vs 4097B (`ERR 108`). | `cd server_c && make test` (`server_c/tests/test_*.c`) | **A** (Protocol, Framing)<br>**B** (Engine, ELO, Bot) |
| **Integration Test (Protocol)** | • Toàn bộ **11 phiên mẫu** (Mục 8.1 → 8.11 của [`protocol_ndjson.md`](protocol_ndjson.md)).<br>• Toàn bộ **32 trường hợp biên `#01` – `#32`** (Mục 7.1 của [`protocol_ndjson.md`](protocol_ndjson.md)). | `tests_integration/test_protocol_sessions.py` & `test_edge_cases.py` | **A + B** |
| **Memory & Safety** | • Chạy server qua 20+ ván (PvP, Bot, timeout, disconnect đột ngột, lỗi JSON, đóng socket trễ) rồi gửi `SIGINT` -> 0 leak `cJSON`/`PGresult`/`send_buf`, 0 Use-After-Free. | `valgrind --leak-check=full --track-fds=yes ./connect4_server` | **A + B** |
| **Load & Concurrency** | • 50 client kết nối đồng thời, đăng nhập, `LIST_PLAYERS`, ghép nhiều ván PvP song song + ván đánh `BOT_HARD`. Độ trễ phản hồi `PING` <= `250ms`. | `tests_integration/test_load_50_clients.py` | **A + B** |
| **GUI & LAN E2E** | • Chạy Server C trên máy A, 2 Client Python trên máy khác cùng mạng LAN; test animation, đồng hồ, ngắt mạng giữa ván, xem Replay. | Thử nghiệm thực tế trên LAN | **C** (chủ trì) + **A + B** |

---

## 8. Đối chiếu Tiêu chí Chấm điểm, Definition of Done & Ghi chú Báo cáo

### 8.1 Đối chiếu Yêu cầu Đề bài (`General Requirement.txt`)

| Hạng mục chấm điểm | Thang điểm | Giải pháp kỹ thuật của Nhóm 11 | Mốc hoàn thành | Phụ trách |
|---|---:|---|:-:|---|
| **Stream handling** | 1 | Buffer đọc từng kết nối, tách `\n`, xử lý dính/tách gói TCP, xả dòng > 4096B (`ERR 108`) | **M1** | **A** (`network.c`) |
| **Socket I/O trên server** | 2 | Non-blocking TCP + `poll()` đơn luồng, write buffer `POLLOUT`, deferred close | **M1** | **A** (`network.c`, `main.c`) |
| **Account registration & management** | 2 | `REGISTER`, `CHANGEPASS`, `PROFILE`, lưu PostgreSQL với SHA-512 `crypt_r()` + salt | **M1–M2** | **A + B** (`lobby.c`, `database.c`) |
| **Login & session management** | 2 | `LOGIN` (check pass trước `ERR 104`), `LOGOUT`, `PING` 15s từ lúc connect / timeout 45s | **M1–M2** | **A** (`lobby.c`) |
| **List of ready players** | 2 | `LIST_PLAYERS` (tối đa 40, ưu tiên `IDLE`) + push event realtime `STATUS_CHANGE` | **M2** | **A** (`lobby.c`) |
| **Send a challenge** | 2 | `CHALLENGE` (kèm `turn_time`), chặn tự thách đấu/trùng/chéo | **M2** | **A** (`lobby.c`) |
| **Accept / Decline a challenge** | 1 | `ACCEPT` (DB-first), `DECLINE`, `CHALLENGE_EXPIRED` sau 30s hoặc khi rời `IDLE` | **M2** | **A** (`lobby.c`) |
| **Transmit move information** | 2 | `MOVE` -> `OK` (`col`, `row`) -> `OPP_MOVE` -> `SYNC` đồng bộ 6 hàng | **M3** | **A + B** (`lobby.c`, `match.c`) |
| **Validate move legality** | 1–3 | Kiểm tra đúng thứ tự: `PAUSED` (`400`), lượt (`201`), kiểu int (`101`), cột `0..6` (`202`), cột đầy (`203`) | **M3** | **B** (`match.c`, `game_engine.c`) |
| **Determine game result** | 1 | Kiểm tra thắng 4 hướng (ngang, dọc, 2 chéo) & hòa đầy 42 ô | **M2–M3** | **B** (`game_engine.c`) |
| **Log game data** | 1 | Tạo `matches` lúc bắt đầu ván và lưu kết quả + `match_moves` trong 1 transaction | **M3** | **B** (`database.c`) |
| **Transmit game results & logs** | 2 | `GAME_OVER` (`result`, `reason`, `elo_delta`, `new_elo`); `HISTORY` (hỗ trợ lọc `PVP`/`BOT`) | **M3–M4** | **A + B** (`match.c`, `lobby.c`, `database.c`) |
| **Save game info & enable replay** | 2 | `GET_GAME` trả danh sách `moves` từ DB + màn hình `gui_replay.py` tua từng bước | **M4** | **B + C** (`database.c`, `gui_replay.py`) |
| **Scoring system (ELO)** | 1–3 | ELO K=32 (khởi đầu 1200) cho PvP & quy tắc bảo vệ ELO Cách A khi đấu Bot | **M2–M3** | **B** (`elo.c`) |
| **Offer resignation / draw** | 1 | `RESIGN`, `DRAW_OFFER` / `DRAW_ACCEPT` / `DRAW_DECLINE`, `DISCONNECT` xử thua | **M3–M4** | **B + C** (`match.c`, `gui_board.py`) |
| **Request rematch** | 1 | `REMATCH` / `REMATCH_DECLINE`, tự giữ `turn_time` & đổi màu `RED` ↔ `YELLOW` | **M4** | **B + C** (`match.c`, `gui_board.py`) |
| **Graphical User Interface (GUI)** | 3 | Giao diện `CustomTkinter` đầy đủ Auth, Lobby realtime, Bàn cờ 6×7 có animation, History, Replay | **M1–M4** | **C** (`client_python/`) |
| **Advanced features** | 2–10 | Bot AI 3 cấp độ (Alpha-Beta ≤ 150ms), Turn Timer + Pause/Resume 60s bù giờ, Matchmaking ELO, Phòng chờ | **M5** | **B + A + C** |

### 8.2 Định nghĩa "Hoàn thành" (Definition of Done)

Một module hoặc tính năng chỉ được tính là **Hoàn thành** khi thỏa mãn cả 5 điều kiện:
1. Biên dịch sạch với `gcc -Wall -Wextra -std=c11` không có warning đối với C, hoặc chạy sạch không lỗi traceback đối với Python.
2. Đúng 100% đặc tả `protocol_ndjson.md` v2.1 và vượt qua các phiên mẫu + edge case `#01`–`#32` liên quan.
3. Có unit test (`make test`) hoặc integration test kiểm chứng; code C chạy qua `valgrind` không báo rò rỉ bộ nhớ hay đọc/ghi vùng nhớ đã giải phóng.
4. Giao diện Python hiển thị và phản hồi chính xác cả trường hợp thành công lẫn trường hợp nhận `ERR` / mất kết nối.
5. Được kiểm tra chéo bởi thành viên còn lại (đặc biệt các điểm chạm A ↔ B và Server ↔ C) trước khi merge vào `main`.

### 8.3 Ghi chú Giới hạn Thiết kế Chủ đích (Đưa vào Báo cáo & Bảo vệ Đồ án)
- **Bảo mật tầng giao vận:** Giao thức NDJSON v2.1 chạy trực tiếp trên TCP thuần phục vụ mục tiêu môn học Lập trình mạng (dễ quan sát gói tin qua `nc` / Wireshark); mật khẩu lưu trữ trên server luôn được băm SHA-512 có salt ngẫu nhiên (`crypt_r`), và trong môi trường thực tế có thể bọc TLS 1.3 qua `stunnel`/OpenSSL mà không cần đổi tầng ứng dụng.
- **Quản lý phiên theo kết nối:** Phiên đăng nhập gắn trực tiếp với kết nối TCP (mất mạng quá 45s hoặc đóng ứng dụng giữa ván xử thua `DISCONNECT` ngay lập tức để trận đấu tốc độ cao 30s/nước không bị treo chờ đối thủ).

> 📌 **Tài liệu chuẩn bị Báo cáo Tiến độ Lần 2 (Full System Design):** Xem kế hoạch riêng, bộ sơ đồ ERD / State Machine / 5 Sequence Diagrams, thiết kế Wireframe 4 màn hình và dàn ý 18 slides tại [`REPORT_2_PLAN.md`](REPORT_2_PLAN.md).

