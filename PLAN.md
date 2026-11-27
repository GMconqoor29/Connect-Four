# Connect Four Online — Kế hoạch Triển khai Chi tiết & Khung Công việc 3 Thành viên

**Nhóm 11:**
- **Thành viên A — Trần Trung Hiếu (20235934):** Server Network (`poll()`, non-blocking TCP, NDJSON framing), Session, Auth Handlers, Lobby, Room, Challenge, ELO Matchmaking & Routing.
- **Thành viên B — Nguyễn Đức Hoàng (20235938):** PostgreSQL Database (`libpq`), Password Hashing (`crypt`), Game Engine (6×7), ELO, Bot AI (3 cấp độ) & Match Lifecycle.
- **Thành viên C — Phạm Song Hào (20235930):** Client Python (`CustomTkinter`), Network Thread & Queue, Mock Server, Game Controls UI & Match Replay.

**Đề tài:** Xây dựng ứng dụng game đối kháng online theo lượt — **Connect Four** (bàn cờ cố định 6 hàng × 7 cột) trên giao thức **NDJSON v2.0 over TCP**.

**Tài liệu gốc & Thứ tự ưu tiên (Source of Truth):**
1. [`protocol_ndjson.md`](protocol_ndjson.md) — Đặc tả giao thức chuẩn (Tiếng Việt)
2. [`server_c/protocol.h`](server_c/protocol.h) — Hằng số, enum, struct, bảng mã lỗi và inline validation helpers dùng chung
3. [`database/schema.sql`](database/schema.sql) — Lược đồ cơ sở dữ liệu PostgreSQL chuẩn
4. [`protocol_ndjson_en.md`](protocol_ndjson_en.md) — Đặc tả giao thức bản Tiếng Anh
5. [`PLAN.md`](PLAN.md) — Tài liệu kế hoạch kỹ thuật và phân công chi tiết này

> [!IMPORTANT]
> **Quy tắc bất biến:** Mọi thay đổi liên quan đến tên lệnh, tên trường JSON, mã lỗi, hoặc luồng trạng thái **bắt buộc** phải thống nhất cả 3 thành viên và cập nhật đồng thời vào `protocol_ndjson.md`, `protocol_ndjson_en.md` và `server_c/protocol.h` **trước khi sửa code**.

---

## 1. Các Quyết định Kỹ thuật Đã Chốt

| Hạng mục | Quyết định chuẩn | Ghi chú cài đặt |
|---|---|---|
| **Server** | C11 (`-std=c11 -Wall -Wextra`), non-blocking TCP socket, `poll()` đơn luồng, cổng `5000` | Không tạo thread mới cho mỗi client; mọi xử lý I/O và timer nằm trong 1 vòng lặp `poll()` |
| **JSON trong C** | Thư viện hệ thống `libcjson-dev` (`#include <cjson/cJSON.h>`, link `-lcjson`) | `server_c/Makefile` đã cấu hình sẵn `-I/usr/include/cjson -lcjson`; **bắt buộc** `cJSON_Delete()` sau mỗi message |
| **Cơ sở dữ liệu** | PostgreSQL, thư viện `libpq` (`#include <libpq-fe.h>`, link `-lpq`) | Dùng `PQexecParams` (parameterized query) 100%, **tuyệt đối không** ghép chuỗi SQL |
| **Mật khẩu** | Băm `crypt()` / `crypt_r()` thuật toán SHA-512 (`$6$`) + salt 16 ký tự từ `/dev/urandom` | Link `-lcrypt`; không lưu plain text; tài khoản Bot có `password_hash = NULL` |
| **Client** | Python 3 + `CustomTkinter`, 1 daemon network thread + `queue.Queue` + `after(50, ...)` | Chỉ Main Tkinter Thread được chạm vào widget; ghi socket bảo vệ bằng `threading.Lock` |
| **Giao thức** | NDJSON v2.0: 1 JSON object/dòng kết thúc `\n`, tối đa `4096` byte/dòng | Lệnh client luôn có `id >= 1`, server trả `OK`/`ERR` echo `id`; Push event không có `id` |
| **Bàn cờ** | Cố định `6` hàng (`0`=đáy .. `5`=đỉnh) × `7` cột (`0`=trái .. `6`=phải), `RED` đi trước | `SYNC` trả 6 chuỗi từ hàng `5` xuống hàng `0`; thắng khi có 4 quân liên tiếp |
| **Chế độ chơi** | 4 chế độ: Phòng (`CREATE_ROOM`/`JOIN_ROOM`), Thách đấu (`CHALLENGE`), Tìm trận (`FIND_MATCH`), Đấu Bot (`PLAY_BOT`) | Cả 4 đều kết nối vào cùng `match.c` và lưu bảng `matches` / `match_moves` |
| **Session & Keep-alive** | Session gắn với socket sau `LOGIN`, không dùng token reconnect. Client `PING` mỗi `15s`, server ngắt sau `45s` im lặng | Mất kết nối giữa ván = xử thua `DISCONNECT` ngay lập tức |
| **Turn Timer & Pause** | `turn_time` mặc định `30s` (`0` = không giới hạn, hoặc `5..120s`). Pause cần đối thủ đồng ý, tối đa `60s` | Khi `RESUME`, cộng bù `(now - pause_start_time)` vào `turn_start_time` |
| **Bot AI & ELO** | 3 mức `EASY` (800), `MEDIUM` (1200), `HARD` (1600). `HARD` giới hạn thời gian ≤ `200ms` | K = 32, khởi đầu 1200. Đấu Bot áp dụng **Cách A**: $\Delta = \max(0, \text{round}(32(S-E)))$ |

---

## 2. Kiến trúc Hệ thống & Cấu trúc Thư mục Dự án

### 2.1 Sơ đồ Kiến trúc & Luồng Dữ liệu

```mermaid
flowchart LR
    subgraph Client["Client Python (Member C)"]
        UI["GUI Frames: auth, lobby, board, replay"]
        Q["recv_queue (queue.Queue)"]
        NET["network_client.py (Thread đọc + Lock ghi + PING 15s)"]
        UI -- "send_command (Lock)" --> NET
        NET -- "put(msg)" --> Q
        Q -- "after(50ms)" --> UI
    end

    subgraph Server["Server C - Single-threaded poll() Loop"]
        MAIN["main.c (A): init, poll loop, timers"]
        NW["network.c (A): non-blocking TCP, 4096B NDJSON framing, POLLOUT buf"]
        LB["lobby.c (A): parser, state machine, auth, room, challenge, matchmaking"]
        MT["match.c (B): match lifecycle, timer, pause, draw, resign, rematch"]
        GE["game_engine.c (B): 6x7 board, drop, 4-in-a-row, SYNC strings"]
        BOT["ai_bot.c (B): Easy/Medium/Hard (Minimax + Alpha-Beta <= 200ms)"]
        ELO["elo.c (B): FIDE K=32 PvP & Bot Cap-0"]
        DB["database.c (B): libpq pool/reconnect, crypt SHA-512, transactions"]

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
    NET <-- "TCP Port 5000 (NDJSON v2.0)" --> NW
    DB <--> PG
```

### 2.2 Cấu trúc Thư mục & Quyền Sở hữu File (Strict File Ownership)

```text
Connect-Four/
├── README.md                      # (Cả nhóm) Hướng dẫn cài đặt & chạy
├── PLAN.md                        # (Cả nhóm) Tài liệu kế hoạch chi tiết này (gitignored)
├── protocol_ndjson.md             # (Cả nhóm) Đặc tả giao thức chuẩn Tiếng Việt
├── protocol_ndjson_en.md          # (Cả nhóm) Đặc tả giao thức Tiếng Anh
├── .gitignore
│
├── database/
│   ├── schema.sql                 # (B) Bảng users, matches, match_moves + seed 3 Bot
│   ├── db_config.env.example      # (B) Mẫu cấu hình PostgreSQL
│   └── db_config.env              # (Local, gitignored) Thông tin DB thật của từng máy
│
├── server_c/
│   ├── Makefile                   # (A/B) Đã có sẵn: -lpq -lcjson -lcrypt -lm
│   ├── protocol.h                 # (Cả nhóm) Đã hoàn thiện 953 dòng hằng số & inline helper
│   ├── main.c                     # (A) Entry point, nạp env, init DB/network/lobby/match, vòng lặp poll
│   ├── network.h / network.c      # (A) Socket listen/accept, pollfds, recv framing, send buffer & POLLOUT
│   ├── lobby.h / lobby.c          # (A) ClientSession, parse/validate, auth, rooms, challenges, matchmaking
│   ├── database.h / database.c    # (B) Kết nối PostgreSQL, PQreset, crypt SHA-512, CRUD & transaction
│   ├── game_engine.h / .c         # (B) Logic bàn cờ 6x7, kiểm tra thắng/hòa, xuất chuỗi SYNC
│   ├── elo.h / elo.c              # (B) Tính điểm ELO PvP và Bot (Cách A)
│   ├── ai_bot.h / ai_bot.c        # (B) AI 3 mức EASY, MEDIUM, HARD (Alpha-Beta + time cap 200ms)
│   ├── match.h / match.c          # (B) Quản lý ván đấu, MOVE, SYNC, Game Controls, Timer, Rematch
│   └── tests/                     # (A+B) Unit test C (engine, elo, bot, framing, helpers)
│
├── client_python/                 # (C) Toàn bộ phía Client
│   ├── requirements.txt           # customtkinter
│   ├── main.py                    # App controller, chuyển màn hình, after(50) poll queue
│   ├── network_client.py          # Socket thread đọc NDJSON, pending[id], Lock ghi, PING 15s
│   ├── mock_server.py             # Server giả lập NDJSON v2.0 để C phát triển GUI song song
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

> [!NOTE]
> **Lưu ý biên dịch đa nền tảng (Ubuntu vs Arch/Fedora):** `server_c/Makefile` hiện dùng `-I/usr/include/postgresql -I/usr/include/cjson`. Trên Ubuntu/Debian (`libpq-dev`, `libcjson-dev`), `libpq-fe.h` nằm trong `/usr/include/postgresql/`. Trên Arch Linux, `libpq-fe.h` nằm thẳng trong `/usr/include/` (nhưng `gcc` vẫn tìm thấy bình thường trong system include path nếu gói `postgresql-libs` đã cài). Không cần tạo `third_party/cJSON` vì hệ thống dùng `libcjson-dev` (`<cjson/cJSON.h>`).

---

## 3. Hợp đồng Giao diện giữa các Module C (API Contracts A ↔ B)

Để **A (Network/Lobby)** và **B (Engine/Match/DB)** code song song mà ghép lại biên dịch được ngay, hai bên thống nhất tuyệt đối các cấu trúc dữ liệu và chữ ký hàm public sau đây.

### 3.1 Cấu trúc Dữ liệu Cốt lõi (`lobby.h` & `match.h`)

```c
/* Định nghĩa kích thước tối đa cho server đơn luồng */
#define MAX_CLIENTS         256
#define MAX_ROOMS           64
#define MAX_ACTIVE_MATCHES  128
#define SEND_BUF_INIT_CAP   16384
#define SEND_BUF_MAX_CAP    131072
```

1. **Tầng Network (`network.h` — Owner: A):**
   - `typedef struct ClientConn ClientConn;`
   - Trường bắt buộc: `int fd`, `char recv_buf[PROTOCOL_RECV_BUF_SIZE]`, `size_t recv_len`, `bool discarding_oversized`, `char *send_buf`, `size_t send_len`, `size_t send_cap`, `int64_t last_active_time`, `void *user_data` (trỏ tới `ClientSession *`).
   - API hàm public để `lobby.c` và `match.c` gọi khi cần gửi tin:
     ```c
     bool network_send_line(ClientConn *conn, const char *json_str);
     bool network_send_json(ClientConn *conn, const cJSON *obj);
     bool network_send_ok(ClientConn *conn, int64_t cmd_id, const char *cmd, cJSON *extra_fields); // takes ownership or copies fields
     bool network_send_err(ClientConn *conn, int64_t cmd_id, bool has_id, ProtocolErrorCode code);
     void network_request_close(ClientConn *conn); // đóng sau khi flush hết send_buf (dùng cho LOGOUT)
     ```
2. **Tầng Session & Lobby (`lobby.h` — Owner: A):**
   - `ClientSession` chứa:
     - `ClientConn *conn;`
     - `bool active;`
     - `int user_id;` (lấy từ `users.id` trong PostgreSQL)
     - `char username[USERNAME_MAX_LEN + 1];`
     - `int elo;`
     - `ClientState state;` (`CONNECTED`, `IDLE`, `IN_ROOM`, `IN_GAME`)
     - `int current_room_id;` (`0` nếu không ở phòng)
     - `int current_match_index;` (`-1` nếu không trong ván)
     - `ProtocolLobbyState lobby_state;` (từ `protocol.h`)
     - `ProtocolRematchState rematch;` (từ `protocol.h`)
   - API hàm `lobby.h` cung cấp cho `match.c` gọi ngược lại khi trận kết thúc hoặc đổi trạng thái:
     ```c
     ClientSession *lobby_find_session_by_username(const char *username);
     void lobby_on_match_started(ClientSession *red, ClientSession *yellow, int room_id);
     void lobby_on_match_ended(ClientSession *red, ClientSession *yellow, int room_id);
     void lobby_broadcast_status_change(const char *username, PlayerStatus status);
     ```
     > **Giải thích `lobby_on_match_ended`:** Chuyển `state` của human về `IDLE`, xóa `current_match_index = -1`, đóng phòng `room_id` (nếu ván bắt đầu từ phòng) để `current_room_id = 0`, thiết lập `rematch_available = true`, `rematch_offered = false`, `last_opponent`, và broadcast `STATUS_CHANGE` (`IDLE`) cho sảnh!
3. **Tầng Database (`database.h` — Owner: B):**
   ```c
   typedef struct {
       PGconn *conn;
       int bot_user_ids[4]; // index theo BotDifficulty (1=EASY, 2=MEDIUM, 3=HARD)
   } DBContext;

   bool db_load_env(const char *path); // hoặc nạp host/port/user/pass/dbname
   bool db_connect(DBContext *db);
   bool db_ensure_connected(DBContext *db); // kiểm tra CONNECTION_OK, nếu hỏng gọi PQreset
   void db_close(DBContext *db);

   // Auth & Account (trả về ProtocolErrorCode: ERR_NONE, ERR_USERNAME_TAKEN, ERR_BAD_CREDENTIALS, ERR_WRONG_OLD_PASSWORD, ERR_SERVER_ERROR...)
   ProtocolErrorCode db_create_user(DBContext *db, const char *username, const char *password);
   ProtocolErrorCode db_verify_login(DBContext *db, const char *username, const char *password, int *out_user_id, int *out_elo);
   ProtocolErrorCode db_change_password(DBContext *db, int user_id, const char *old_pass, const char *new_pass);
   ProtocolErrorCode db_get_profile(DBContext *db, const char *username, ProtocolUserProfile *out_profile);

   // Match & Replay
   ProtocolErrorCode db_match_create(DBContext *db, int red_id, int yellow_id, int turn_time, bool is_bot_match, int *out_game_id);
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
4. **Tầng Match Lifecycle (`match.h` — Owner: B):**
   ```c
   void match_init_all(DBContext *db);
   bool match_create_pvp(ClientSession *red, ClientSession *yellow, int turn_time_sec, int room_id);
   bool match_create_bot(ClientSession *human, BotDifficulty diff, int turn_time_sec, bool human_is_red);
   void match_handle_command(ClientSession *sender, const char *cmd, int64_t cmd_id, const cJSON *msg);
   void match_handle_rematch(ClientSession *sender, int64_t cmd_id);
   void match_handle_rematch_decline(ClientSession *sender, int64_t cmd_id);
   void match_invalidate_rematch_on_leave_idle(ClientSession *leaver); // gọi khi user tạo phòng/tìm trận/logout/disconnect
   void match_on_disconnect(ClientSession *leaver);
   void match_tick_timers(int64_t now);
   ```

---

## 4. Khung Kế hoạch Công việc Chi tiết cho 3 Thành viên

### 4.1 Thành viên A — Trần Trung Hiếu (20235934): Network, Session & Lobby

Phụ trách: `server_c/main.c`, `server_c/network.[hc]`, `server_c/lobby.[hc]`.

| Mã việc | Module | Chi tiết kỹ thuật & Yêu cầu xử lý | Trường hợp biên & Tiêu chí nghiệm thu |
|---|---|---|---|
| **A-01** | `main.c` | • Bỏ qua tín hiệu `SIGPIPE` (`signal(SIGPIPE, SIG_IGN)`) để tránh crash server khi client rớt đột ngột lúc server đang `send()`.<br>• Bắt `SIGINT`/`SIGTERM` để thoát vòng lặp sạch sẽ, đóng các socket và gọi `db_close()`.<br>• Nạp `database/db_config.env`, gọi `db_connect()`, khởi tạo `network_init(port)`, `lobby_init()`, `match_init_all(&db)`.<br>• Chạy vòng lặp `poll(fds, nfds, 500)`: xử lý `POLLIN`/`POLLOUT`/`POLLERR`/`POLLHUP`, sau mỗi lượt gọi `lobby_tick(now)` và `match_tick_timers(now)` với `now = (int64_t)time(NULL)`. | Server không bị crash bởi `SIGPIPE`, giải phóng bộ nhớ sạch khi Ctrl+C (`valgrind` báo 0 definitely lost). |
| **A-02** | `network.[hc]` | • Mở listen socket TCP với `SO_REUSEADDR`, đặt `O_NONBLOCK`, bind `INADDR_ANY:5000`, `listen(fd, 128)`.<br>• Quản lý mảng `pollfd fds[MAX_CLIENTS + 1]` và mảng `ClientConn conns[MAX_CLIENTS]`.<br>• Khi `listen_fd` có `POLLIN`: vòng lặp `accept()` cho tới khi `EAGAIN`/`EWOULDBLOCK`, đặt socket mới `O_NONBLOCK`, khởi tạo `ClientConn`, đặt `last_active_time = now`, gọi `lobby_on_connect(conn)`. Nếu đầy `MAX_CLIENTS`, đóng ngay socket mới. | Chấp nhận nhiều client kết nối cùng lúc trong 1 lần `poll()` mà không block. |
| **A-03** | `network.[hc]` | • **Stream Framing NDJSON (bắt buộc chuẩn):** Khi client `POLLIN`, gọi `recv()` vào buffer tạm và xử lý theo byte:<br>  1. Nếu `conn->discarding_oversized == true`: tìm `\n` đầu tiên; nếu chưa có thì vứt toàn bộ dữ liệu mới; nếu thấy `\n` thì đặt `discarding_oversized = false` và tiếp tục phần sau `\n`.<br>  2. Ngược lại, nối vào `recv_buf`. Mỗi khi tìm thấy `\n`: kiểm tra tổng độ dài dòng (kể cả `\n`) <= `4096`; cắt bỏ `\r` ngay trước `\n` nếu có; nếu dòng rỗng sau cắt thì bỏ qua hoặc trả `107`; gọi `lobby_on_line(conn, line)`.<br>  3. Nếu chưa thấy `\n` mà `recv_len >= PROTOCOL_MAX_LINE_LEN` (4096): gửi ngay `ERR 108` (`id: null`), xóa `recv_buf`, bật `discarding_oversized = true`. | • Test 1 `recv` chứa nửa dòng JSON.<br>• Test 1 `recv` chứa 3 dòng JSON dính nhau.<br>• Test dòng `4096` byte hợp lệ vs dòng `4097` byte -> trả `ERR 108`, dòng kế tiếp sau `\n` vẫn hoạt động bình thường. |
| **A-04** | `network.[hc]` | • **Write Buffer & `POLLOUT`:** Mỗi `ClientConn` giữ `send_buf` (khởi tạo 16KB, tự `realloc` tối đa 128KB nếu cần khi `LIST_PLAYERS`/`HISTORY` lớn).<br>• Khi gọi `network_send_line`: thử `send()` ngay nếu buffer đang rỗng; phần chưa gửi hết (hoặc `EAGAIN`) nối vào `send_buf` và **bật cờ `POLLOUT`** trên `fds[i].events`.<br>• Khi `POLLOUT` kích hoạt: gửi tiếp từ `send_buf`; khi `send_len == 0` **bắt buộc tắt cờ `POLLOUT`** để tránh `poll()` quay vòng 100% CPU.<br>• Hỗ trợ cờ `close_after_flush`: dùng cho `LOGOUT` để đảm bảo `OK` gửi tới client trước khi `close(fd)`. | Không busy-spin CPU khi rảnh; không mất hoặc cắt cụt phản hồi `HISTORY`/`LIST_PLAYERS` lớn. |
| **A-05** | `lobby.c` | • **Parse & Pre-dispatch Guard:**<br>  1. Cập nhật `conn->last_active_time = now`.<br>  2. `cJSON *root = cJSON_Parse(line)`: nếu `NULL` hoặc `!cJSON_IsObject(root)` -> `ERR 107` (`id: null`).<br>  3. Kiểm tra `"id"`: phải tồn tại và là số nguyên (kiểm tra `cJSON_IsNumber` và `valuedouble == (double)valueint`). Nếu thiếu hoặc không phải số -> `ERR 107` (`id: null`). Nếu `<= 0` -> `ERR 101` (echo `id`).<br>  4. Kiểm tra `"type"`: phải là `cJSON_IsString` và không rỗng -> thiếu/sai kiểu trả `ERR 107` (echo `id` nếu đã đọc được).<br>  5. Kiểm tra lệnh hợp lệ trong `protocol_is_cmd_allowed_in_state`: nếu lệnh không thuộc danh sách lệnh của giao thức -> `ERR 100 unknown_command` (lưu ý tách biệt check tên lệnh tồn tại `100` trước khi check `protocol_is_cmd_allowed_in_state` `400`!).<br>  6. Nếu `session->state == CLIENT_STATE_IDLE` và `protocol_is_cmd_blocked_while_searching(cmd, session->lobby_state.is_searching_match)` -> `ERR 400 invalid_state`.<br>  7. Luôn gọi `cJSON_Delete(root)` ở mọi đường thoát. | Phân biệt chính xác `ERR 100` (lệnh lạ), `ERR 107` (JSON hỏng / thiếu `type`/`id`), `ERR 101` (sai kiểu tham số), `ERR 400` (sai trạng thái / đang tìm trận). Không rò rỉ bộ nhớ `cJSON`. |
| **A-06** | `lobby.c` | • **Heartbeat & Timeout:** Xử lý `PING` ở mọi trạng thái -> trả `{"type":"OK","id":id,"cmd":"PING"}`.<br>• Trong `lobby_tick(now)`: duyệt mọi kết nối active; nếu `now - conn->last_active_time >= PROTOCOL_TIMEOUT_SEC` (45s) -> gọi `lobby_on_disconnect(conn)`. | Kết nối im lặng đúng 45s bị ngắt; nếu đang `IN_GAME` đối thủ nhận ngay `GAME_OVER DISCONNECT`. |
| **A-07** | `lobby.c` | • **Auth & Account Handlers:**<br>  - `REGISTER` (`user`, `pass`): check kiểu string (`ERR 101`), `protocol_is_valid_username` & `protocol_is_valid_password` (`ERR 105`), `protocol_has_bot_prefix` (`ERR 103`), gọi `db_create_user` (`OK`, `ERR 103`, `ERR 500`).<br>  - `LOGIN` (`user`, `pass`): check format (`ERR 105`), check nếu `user` đã đăng nhập ở session khác (`ERR 104 already_logged_in`), gọi `db_verify_login` (`ERR 102`, `ERR 500`), chuyển `state = CLIENT_STATE_IDLE`, trả `OK` kèm `"elo"`, broadcast `STATUS_CHANGE` (`IDLE`).<br>  - `LOGOUT`: dọn dẹp challenge/matchmaking/room/match (kể cả xử thua nếu đang `IN_GAME`, báo `REMATCH_DECLINED` nếu đang có rematch pending), gửi `OK`, đặt `close_after_flush`, broadcast `STATUS_CHANGE` (`OFFLINE`).<br>  - `CHANGEPASS` (`old`, `new`): check format cả 2 (`ERR 105`), gọi `db_change_password` (`ERR 106`, `ERR 500`).<br>  - `PROFILE` (`user` tùy chọn): gọi `db_get_profile` (nếu bỏ `user` dùng `session->username`), trả `user, elo, wins, losses, draws, bot_wins, bot_losses, bot_draws` (`ERR 301`, `ERR 500`). | • Đăng nhập `BOT_HARD` -> `ERR 102`.<br>• Đăng ký `bot_test` -> `ERR 103`.<br>• `LOGIN` lần 2 trên cùng kết nối -> `ERR 400`.<br>• `LOGIN` cùng acc ở socket khác -> `ERR 104`. |
| **A-08** | `lobby.c` | • **Presence & Room Handlers:**<br>  - `LIST_PLAYERS`: gom tối đa `40` session đã đăng nhập, ưu tiên `IDLE` -> `IN_ROOM` -> `IN_GAME`.<br>  - `STATUS_CHANGE`: helper broadcast gửi cho mọi session ở `IDLE` (trừ người đổi nếu đang offline).<br>  - `CREATE_ROOM` (`turn_time` tùy chọn, mặc định 30): check `protocol_is_valid_turn_time` (`ERR 101`); hủy challenge & rematch pending; tạo phòng `ROOM_STATUS_WAITING`, chuyển host `IN_ROOM`, trả `OK` (`room_id`, `turn_time`), broadcast `STATUS_CHANGE`.<br>  - `JOIN_ROOM` (`room_id`): tìm phòng (`ERR 401`), check `WAITING` và `players == 1` (`ERR 402`), hủy challenge & rematch pending của guest và host, trả `OK` cho guest, gửi `ROOM_JOINED` cho host, chuyển phòng sang `PLAYING`, chuyển cả 2 sang `IN_GAME`, gọi `match_create_pvp(host, guest, turn_time, room_id)`, broadcast `STATUS_CHANGE` (`IN_GAME`).<br>  - `LEAVE_ROOM`: chỉ cho phép khi `IN_ROOM` (`WAITING`); nếu host rời -> xóa phòng, chuyển về `IDLE`, trả `OK`, broadcast `STATUS_CHANGE`.<br>  - `LIST_ROOMS`: trả tối đa `40` phòng (`room_id`, `host`, `players`, `status`, `turn_time`). | Phòng đủ 2 người tự động `GAME_START` ngay sau `ROOM_JOINED`; phòng bị dọn sạch sau `GAME_OVER` hoặc khi host rớt mạng lúc chờ. |
| **A-09** | `lobby.c` | • **Challenge System:**<br>  - `CHALLENGE` (`user`, `turn_time` tùy chọn): check `turn_time` (`ERR 101`), check `strcmp(user, self) == 0` (`ERR 304`), check `has_outgoing_challenge` (`ERR 400`), tìm target (`NULL` -> `ERR 301`), check `protocol_is_cross_challenge` (nếu có -> hủy challenge của target, gửi `CHALLENGE_EXPIRED` cho target, trả `ERR 400` cho sender!), check target `state != IDLE` hoặc `target->is_searching_match` (`ERR 302`). Lưu thông tin outgoing challenge + timestamp `now`, trả `OK`, gửi `CHALLENGED` cho target.<br>  - `ACCEPT` (`user`): tìm sender của challenge (`ERR 303` nếu không có lời mời từ `user` tới mình), xóa cờ challenge của sender, hủy mọi challenge khác & rematch pending của cả 2, trả `OK`, gọi `match_create_pvp(challenger, accepter, turn_time, 0)`, broadcast `STATUS_CHANGE` (`IN_GAME`).<br>  - `DECLINE` (`user`): check có lời mời từ `user` (`ERR 303`), xóa cờ challenge, trả `OK`, gửi `CHALLENGE_DECLINED` cho `user`.<br>  - Helper `lobby_cancel_challenges_involving(session)`: khi `session` rời `IDLE`, hủy mọi outgoing/incoming challenge của `session` và gửi `CHALLENGE_EXPIRED` cho đối tác còn lại.<br>  - Trong `lobby_tick(now)`: challenge quá `30s` -> gửi `CHALLENGE_EXPIRED` cho cả 2 phía (kèm `user` của bên kia). | Đảm bảo xử lý chuẩn cả thách đấu chéo, tự thách đấu, thách đấu người đang `FIND_MATCH`, và hết hạn sau `30s`. |
| **A-10** | `lobby.c` | • **Matchmaking, PLAY_BOT & History/Game Routing:**<br>  - `FIND_MATCH`: hủy challenge & rematch pending, đặt `is_searching_match = true`, `search_start_time = now`, trả `OK`.<br>  - `CANCEL_MATCH`: đặt `is_searching_match = false`, trả `OK`.<br>  - Trong `lobby_tick(now)`: quét người đang `is_searching_match`; công thức nới biên ELO: `window(wait) = (wait >= 25) ? 9999 : 100 + (wait / 5) * 100`. Chọn cặp `(p1, p2)` có `|elo1 - elo2| <= max(window(w1), window(w2))` với chênh lệch ELO nhỏ nhất; hủy challenge/rematch, chuyển `IN_GAME`, gọi `match_create_pvp(p1, p2, 30, 0)`.<br>  - `PLAY_BOT` (`difficulty`, `turn_time` tùy chọn): validate `difficulty` (`EASY`/`MEDIUM`/`HARD`) và `turn_time` (`ERR 101`), hủy challenge/rematch pending, trả `OK`, chuyển `IN_GAME`, gọi `match_create_bot(session, diff, turn_time, true)`.<br>  - `HISTORY` (`limit`, `mode`): validate `limit` (`1..30`, mặc định 20 -> `ERR 101`), `mode` (`"PVP"`/`"BOT"` hoặc omitted -> `ERR 101`), gọi `db_get_history`, đóng gói mảng `games` JSON trả `OK`.<br>  - `GET_GAME` (`game_id`): validate `game_id` int dương (`ERR 101`), gọi `db_get_game` (`ERR 404` nếu không thấy), trả `OK` kèm `game_id`, `red`, `yellow`, `winner`, `moves`. | Chặn mọi lệnh sảnh khác khi đang `FIND_MATCH` (`ERR 400`), tự động ghép cặp theo ELO, hỗ trợ lọc `HISTORY` theo `PVP`/`BOT`. |
| **A-11** | `lobby.c` | • **Disconnect Cleanup (`lobby_on_disconnect`):** Khi client rớt mạng / EOF / timeout 45s / `LOGOUT`:<br>  1. Gọi `lobby_cancel_challenges_involving(session)`<br>  2. Tắt `is_searching_match`<br>  3. Gọi `match_invalidate_rematch_on_leave_idle(session)`<br>  4. Nếu đang `IN_ROOM`: xóa phòng nếu là host<br>  5. Nếu đang `IN_GAME`: gọi `match_on_disconnect(session)` (xử thua + lưu DB + báo đối thủ)<br>  6. Broadcast `STATUS_CHANGE` (`OFFLINE`) nếu đã đăng nhập<br>  7. Giải phóng slot `ClientSession` và `ClientConn`. | Đảm bảo không để lại session ma (ghost session) khiến đăng nhập lại dính `ERR 104`. |

---

### 4.2 Thành viên B — Nguyễn Đức Hoàng (20235938): Database, Engine, ELO, Match Lifecycle & Bot AI

Phụ trách: `database/schema.sql`, `database/db_config.env.example`, `server_c/database.[hc]`, `server_c/game_engine.[hc]`, `server_c/elo.[hc]`, `server_c/ai_bot.[hc]`, `server_c/match.[hc]`.

| Mã việc | Module | Chi tiết kỹ thuật & Yêu cầu xử lý | Trường hợp biên & Tiêu chí nghiệm thu |
|---|---|---|---|
| **B-01** | `database/` | • Kiểm tra và dùng chuẩn [`database/schema.sql`](database/schema.sql) (3 bảng `users`, `matches`, `match_moves`, seed 3 Bot `BOT_EASY`/`BOT_MEDIUM`/`BOT_HARD`, 2 index `idx_matches_red_ended`, `idx_matches_yellow_ended`).<br>• Viết parser `db_load_env("database/db_config.env")` đọc `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE` (bỏ qua dòng `#` và dòng trống, ưu tiên biến môi trường hệ thống nếu đã set). | Chạy `psql -d connect_four -f database/schema.sql` thành công không lỗi; idempotent khi chạy lại. |
| **B-02** | `database.[hc]` | • Kết nối `PQconnectdbParams` hoặc conninfo từ env.<br>• `db_ensure_connected(db)`: kiểm tra `PQstatus(db->conn) == CONNECTION_OK`. Nếu lỗi, log ra `stderr` và gọi `PQreset(db->conn)`. Nếu vẫn lỗi, trả `false` để handler trả `ERR 500 server_error`.<br>• Lúc khởi động, truy vấn `SELECT id, username FROM users WHERE is_bot = TRUE` để lưu vào `db->bot_user_ids[1..3]` (kiểm tra đủ 3 Bot, nếu thiếu in cảnh báo rõ ràng kêu chạy `schema.sql`). | Mọi truy vấn DB đều dùng `PQexecParams`, luôn `PQclear(res)` ở mọi nhánh. Chống crash khi PostgreSQL tạm khởi động lại. |
| **B-03** | `database.[hc]` | • **Crypto & Auth SQL:**<br>  - Hàm `crypto_hash_password`: đọc 12-16 byte từ `/dev/urandom`, ánh xạ sang bảng chữ cái `./0-9A-Za-z`, tạo salt `"$6$<16chars>$"`, gọi `crypt_r(pass, salt, &data)` (`_GNU_SOURCE` đã có trong Makefile). Kiểm tra kết quả khác `NULL` và dài > 20.<br>  - Hàm `crypto_verify_password`: gọi `crypt_r(input, stored_hash, &data)`, so sánh bằng hàm constant-time.<br>  - `db_create_user`: `INSERT INTO users (username, password_hash) VALUES ($1, $2)`; kiểm tra `PQresultErrorField(res, PG_DIAG_SQLSTATE)` == `"23505"` -> trả `ERR_USERNAME_TAKEN` (103).<br>  - `db_verify_login`: `SELECT id, password_hash, elo, is_bot FROM users WHERE username = $1`; từ chối `ERR 102` nếu không có row, `is_bot == 't'`, `PQgetisnull(res, 0, 1)` (`password_hash` NULL), hoặc sai mật khẩu.<br>  - `db_change_password`: verify mật khẩu cũ (`ERR 106` nếu sai), hash mật khẩu mới, `UPDATE users SET password_hash = $1 WHERE id = $2`. | Passwords lưu trong PostgreSQL bắt đầu bằng `$6$...`. Không thể login vào `BOT_EASY`/`BOT_MEDIUM`/`BOT_HARD`. |
| **B-04** | `database.[hc]` | • **Profile, Match Persistence & Replay SQL:**<br>  - `db_get_profile`: `SELECT username, elo, wins, losses, draws, bot_wins, bot_losses, bot_draws FROM users WHERE username = $1`. Nếu 0 row -> `ERR 301`.<br>  - `db_match_create`: `INSERT INTO matches (red_id, yellow_id, turn_time, is_bot_match) VALUES ($1, $2, $3, $4) RETURNING id` -> lấy `game_id` ngay lúc `GAME_START`.<br>  - `db_match_finish`: thực hiện trong transaction `BEGIN` ... `COMMIT` (gặp lỗi lập tức `ROLLBACK` + trả `ERR 500`):<br>    1. `UPDATE matches SET winner=$2, reason=$3, red_elo_delta=$4, yellow_elo_delta=$5, ended_at=now() WHERE id=$1`<br>    2. Vòng lặp `INSERT INTO match_moves (match_id, move_no, col) VALUES ($1, $2, $3)` cho `move_no = 1..move_count`<br>    3. Cập nhật `users` (bỏ qua Bot!): nếu `is_bot_match`, cộng `elo = elo + delta` và tăng `bot_wins`/`bot_losses`/`bot_draws`; nếu PvP, cộng `elo = elo + delta` và tăng `wins`/`losses`/`draws` cho cả 2 user.<br>  - `db_get_history`: lọc `ended_at IS NOT NULL AND (red_id=$1 OR yellow_id=$1)` + điều kiện `mode_filter` (`"PVP"` -> `is_bot_match = FALSE`, `"BOT"` -> `is_bot_match = TRUE`), `ORDER BY ended_at DESC LIMIT $2`. Tính `opponent`, `result` (`WIN`/`LOSS`/`DRAW` theo góc nhìn `$1`), `elo_delta` tương ứng với màu của `$1`, `time = EXTRACT(EPOCH FROM ended_at)::BIGINT`.<br>  - `db_get_game`: lấy thông tin `matches` JOIN 2 lần `users` (`ended_at IS NOT NULL`) -> không có trả `ERR 404`; lấy `SELECT col FROM match_moves WHERE match_id=$1 ORDER BY move_no ASC`. | Dữ liệu nhất quán tuyệt đối trong 1 transaction; ván dở dang do sập server (`ended_at IS NULL`) không hiện trong `HISTORY` và `GET_GAME`. |
| **B-05** | `game_engine.[hc]` | • **Pure Connect Four Logic (6×7):**<br>  - `engine_init_board(ProtocolBoardState *b)`: `grid[r][c] = PIECE_NONE`, `current_turn = PIECE_RED`.<br>  - `engine_can_drop(const ProtocolBoardState *b, int col)`: check `0 <= col < 7` và `b->grid[BOARD_ROWS - 1][col] == PIECE_NONE` (hàng trên cùng index 5 còn trống).<br>  - `engine_drop_piece(ProtocolBoardState *b, int col, PieceColor color, int *out_row)`: quét `r = 0 .. BOARD_ROWS - 1`, tìm ô `PIECE_NONE` đầu tiên, đặt `color`, gán `*out_row = r`.<br>  - `engine_check_win(const ProtocolBoardState *b, int row, int col, PieceColor color)`: kiểm tra 4 vector `(0,1)`, `(1,0)`, `(1,1)`, `(1,-1)`; mỗi vector đếm liên tiếp về 2 phía `+d` và `-d`, tổng `1 + pos + neg >= 4`.<br>  - `engine_is_board_full(const ProtocolBoardState *b)`: kiểm tra tất cả `col = 0..6` tại hàng đỉnh `BOARD_ROWS - 1` đều khác `PIECE_NONE`.<br>  - `engine_board_to_strings(const ProtocolBoardState *b, char out[6][8])`: xuất `out[0]` tương ứng **hàng `5` (trên cùng)** xuống `out[5]` tương ứng **hàng `0` (đáy)**, mỗi hàng kết thúc `\0`. | Vượt qua toàn bộ unit test: thắng hàng đáy, thắng cột biên, thắng 2 đường chéo qua góc, bàn đầy hòa 42 nước, thả vào cột đầy trả `false`. |
| **B-06** | `elo.[hc]` | • `elo_expected(int my_elo, int opp_elo)`: `1.0 / (1.0 + pow(10.0, (opp_elo - my_elo) / 400.0))`.<br>• `elo_compute_pvp(int red_elo, int yellow_elo, PieceColor winner, int *red_delta, int *yellow_delta)`: `S_red = (winner==RED)? 1.0 : (winner==YELLOW ? 0.0 : 0.5)`, `S_yellow = 1.0 - S_red`, dùng `(int)llround(32.0 * (S - E))` tính từ ELO **trước** trận.<br>• `elo_compute_bot(int player_elo, int bot_elo, GameResult result)`: tính `raw = (int)llround(32.0 * (S - E))`, trả `(raw < 0) ? 0 : raw` (**Cách A**: không bao giờ trừ điểm). | Khớp chính xác bảng giá trị chuẩn (VD: 1200 vs 1200 thắng +16/-16; 1200 vs `BOT_EASY` 800 thắng +3, hòa/thua 0; 1200 vs `BOT_HARD` 1600 thắng +29, hòa +13, thua 0). |
| **B-07** | `ai_bot.[hc]` | • **Đánh giá bàn cờ & Tìm kiếm nước đi (≤ 200ms):**<br>  - Hàm `evaluate_board`: chấm mọi cửa sổ 4 ô ngang/dọc/chéo (4 quân mình = +100000; 3 mình + 1 trống = +5; 2 mình + 2 trống = +2; 3 địch + 1 trống = -4; mỗi quân ở cột giữa `col==3` = +3).<br>  - **EASY (depth 1):** thắng ngay trong 1 nước -> chặn địch thắng trong 1 nước -> chọn ngẫu nhiên có trọng số ưu tiên cột giữa.<br>  - **MEDIUM (depth 4):** Minimax + Alpha-Beta; thêm ~15% xác suất chọn nước tốt thứ 2 (nếu không phải nước thắng/bắt buộc chặn) để không quá cứng.<br>  - **HARD (depth 7-8):** Minimax + Alpha-Beta + Move ordering `{3, 2, 4, 1, 5, 0, 6}` + điểm thắng sớm `+(1000000 - depth)` / thua muộn `-(1000000 - depth)`. Dùng Iterative Deepening kiểm tra thời gian thực (`clock_gettime(CLOCK_MONOTONIC)`) dừng ngay nếu vượt `150ms` (luôn có sẵn nước tốt nhất từ độ sâu trước!). | Bot `HARD` thắng người chơi trung bình, **không bao giờ mất quá 200ms/nước** khi benchmark trên hàng loạt thế cờ để không làm lag `poll()` của các client khác. |
| **B-08** | `match.[hc]` | • **Quản lý Ván đấu, Controls, Timer & Rematch:**<br>  - Mảng `Match matches[MAX_ACTIVE_MATCHES]` lưu: `active`, `game_id`, `room_id`, `red`, `yellow`, `red_user_id`, `yellow_user_id`, `red_name`, `yellow_name`, `red_elo`, `yellow_elo`, `is_bot_match`, `bot_diff`, `bot_color`, `ProtocolBoardState board`, `ProtocolMatchControls ctrl`, `int moves[42]`, `int move_count`.<br>  - `match_create_pvp` / `match_create_bot`: gọi `db_match_create` lấy `game_id` (**nếu lỗi DB -> hủy tạo trận, trả `ERR 500`, không chuyển state**), gửi `GAME_START` cho người chơi.<br>  - `handle_move`: kiểm tra thứ tự `is_paused` (`ERR 400`) -> đúng lượt (`ERR 201`) -> `col` kiểu integer (`ERR 101`) -> `0..6` (`ERR 202`) -> cột chưa đầy (`ERR 203`). Thả quân, `protocol_controls_on_valid_move(&m->ctrl, now)`, gửi `OK` (`col`, `row`) cho người đi **trước**, gửi `OPP_MOVE` cho đối thủ (nếu PvP). Check `CONNECT4`/`BOARD_FULL` -> nếu hết ván gọi `match_finish`. Nếu chưa hết và là Bot match -> chuyển lượt sang Bot, gọi `bot_choose_move`, thả quân Bot, reset `turn_start_time = now`, gửi `OPP_MOVE` cho người chơi, check hết ván lần nữa.<br>  - `handle_sync`: gửi `OK` kèm `board` (6 chuỗi từ hàng 5 xuống 0) và `turn`.<br>  - `handle_resign`: `match_finish` với `GAME_OVER_REASON_RESIGN`.<br>  - `handle_draw_*`: cấm `DRAW_OFFER` khi `is_bot_match` / `is_paused` / đã có offer (`ERR 400`); cấm tự accept/decline (`ERR 403`).<br>  - `handle_pause_*` / `handle_resume`: với Bot, `PAUSE_OFFER` tự accept và gửi `PAUSED` ngay; khi `PAUSED` chặn `MOVE`/`DRAW_OFFER`/`PAUSE_OFFER` bằng `protocol_is_cmd_blocked_while_paused` (`ERR 400`); tự `RESUMED` sau `60s`; `RESUME` gọi `protocol_controls_on_resume` cộng bù thời gian.<br>  - `match_tick_timers(now)`: kiểm tra auto-resume `60s` và `turn_time` timeout (`GAME_OVER TIMEOUT`).<br>  - `match_finish`: tính ELO (`elo_compute_pvp` hoặc `elo_compute_bot`), gọi `db_match_finish` (cập nhật ELO trong `ClientSession` của human), gọi `lobby_on_match_ended` (trả state về `IDLE`, xóa phòng, bật `rematch_available`), gửi `GAME_OVER` cho các client còn kết nối.<br>  - `REMATCH` / `REMATCH_DECLINE`: check `rematch_available`, đối thủ vẫn `IDLE` (nếu rời đi -> `ERR 301` hoặc `ERR 400`), check gửi trùng (`ERR 400`). Nếu Bot match: Bot đồng ý ngay, đổi màu; nếu Bot cầm `RED` thì sau `GAME_START` gọi `bot_choose_move` và gửi ngay `OPP_MOVE` nước đầu của Bot! Nếu `match_invalidate_rematch_on_leave_idle` được gọi khi đối thủ đang `rematch_offered`: gửi `REMATCH_DECLINED` cho đối thủ ngay. | Vượt qua toàn bộ 11 phiên mẫu và các edge case #19-#32 trong `protocol_ndjson.md`. |

---

### 4.3 Thành viên C — Phạm Song Hào (20235930): Client GUI (CustomTkinter), Network Thread, Mock Server & Replay

Phụ trách: Toàn bộ thư mục `client_python/`.

| Mã việc | Module | Chi tiết kỹ thuật & Yêu cầu xử lý | Trường hợp biên & Tiêu chí nghiệm thu |
|---|---|---|---|
| **C-01** | `requirements.txt` & `protocol_const.py` | • Khai báo `customtkinter>=5.2.0` trong `requirements.txt`.<br>• Tạo `protocol_const.py` đồng bộ toàn bộ hằng số từ `protocol.h`: port `5000`, `MAX_LINE_LEN = 4096`, `PING_INTERVAL_MS = 15000`, regex username `^[A-Za-z0-9_]{3,16}$`, password `6..32` không whitespace, bảng ánh xạ mã lỗi sang thông báo thân thiện tiếng Việt cho người dùng. | Cài đặt nhanh qua `pip install -r requirements.txt`; không hard-code chuỗi magic rải rác. |
| **C-02** | `network_client.py` | • **Thread mạng & Hàng đợi:**<br>  - Hàm `connect(host, port)` thiết lập TCP socket (timeout connect 5s, sau đó bỏ timeout cho thread đọc).<br>  - **Reader Thread (daemon):** đọc `recv(4096)`, nối vào buffer `bytes`, tách theo `\n` (bỏ `\r`), decode UTF-8, `json.loads()`, đưa dict vào `self.recv_queue`. Khi `recv` trả `b""` hoặc ném `OSError` -> đưa `{"_internal": "DISCONNECTED", "reason": ...}` vào `recv_queue`.<br>  - **Thread-safe Send:** giữ `self.send_lock = threading.Lock()` và bộ đếm `id` tăng dần từ `1`. Hàm `send_command(cmd_type, payload, on_ok=None, on_err=None)` lưu callback vào `self.pending[cmd_id]`, serialize JSON compact (`json.dumps(..., separators=(",", ":")) + "\n"`), kiểm tra `<= 4096` byte, gửi qua `sendall` trong `send_lock`.<br>  - **Heartbeat `PING`:** chỉ gửi `PING` mỗi `15s` khi `is_logged_in == True` (dùng `root.after(15000, ...)` hoặc timer thread dùng chung `send_lock`). | Đảm bảo gửi đồng thời `PING` và `MOVE` không bao giờ làm xen kẽ byte trên TCP stream. Xử lý đúng khi 1 `recv()` nhận nhiều dòng JSON dính nhau. |
| **C-03** | `mock_server.py` | • Server TCP giả lập chuẩn NDJSON v2.0 bằng Python (`select` hoặc multi-thread socket server) chạy ở cổng `5000`:<br>  - Hỗ trợ `REGISTER`, `LOGIN`, `LOGOUT`, `CHANGEPASS`, `PROFILE`, `LIST_PLAYERS`, `CREATE_ROOM`, `JOIN_ROOM`, `LEAVE_ROOM`, `LIST_ROOMS`, `CHALLENGE`/`ACCEPT`/`DECLINE`, `FIND_MATCH`/`CANCEL_MATCH`, `PLAY_BOT`, `MOVE`, `SYNC`, `RESIGN`, `DRAW_*`, `PAUSE_*`, `RESUME`, `REMATCH`/`REMATCH_DECLINE`, `HISTORY` (đủ 2 mode `PVP` & `BOT`), `GET_GAME`, `PING`.<br>  - Có cờ/phím mô phỏng push event bất ngờ (VD: có người mời `CHALLENGED` đúng lúc client gửi `LIST_PLAYERS`, hoặc Bot tự đi sau 300ms, hoặc `PAUSE_OFFERED` từ đối thủ giả). | Cho phép thành viên C kiểm thử 100% giao diện & luồng event từ Tuần 1 mà không bị phụ thuộc tiến độ Server C của A & B. |
| **C-04** | `main.py` | • **App Shell & Event Dispatcher:**<br>  - Quản lý `App(ctk.CTk)` và 4 khung màn hình (`gui_auth`, `gui_lobby`, `gui_board`, `gui_replay`).<br>  - Vòng lặp `after(50, self._poll_queue)` rút hết message trong `recv_queue`:<br>    1. `_internal == "DISCONNECTED"`: reset state, ngừng `PING`, hiện dialog báo mất kết nối, chuyển về `gui_auth`.<br>    2. `type in ("OK", "ERR")`: lấy `msg["id"]` tra trong `pending` -> gọi callback `on_ok` hoặc `on_err` (mặc định hiển thị toast/messagebox lỗi thân thiện nếu không có `on_err` riêng).<br>    3. Các push event khác: điều phối đúng vào phương thức `on_server_event(msg)` của frame hiện tại (và lưu biến toàn cục như `current_user`, `current_elo`). | Tuyệt đối không chặn Main Thread; mọi phản hồi ghép theo `id` nên không bao giờ nhầm khi `CHALLENGED` hoặc `STATUS_CHANGE` chen ngang. |
| **C-05** | `gui_auth.py` | • Form chọn `Host` (mặc định `127.0.0.1`) & `Port` (`5000`) + Nút chuyển qua lại giữa **Đăng nhập (`LOGIN`)** và **Đăng ký (`REGISTER`)**.<br>• Kiểm tra định dạng ngay trước khi gửi (`username` 3–16 ký tự `[A-Za-z0-9_]`, không bắt đầu bằng `BOT_` khi đăng ký; `password` 6–32 ký tự không dấu cách) + disable nút submit trong lúc chờ server trả `OK`/`ERR` để tránh bấm đúp.<br>• Đăng ký xong hiện thông báo thành công và chuyển sẵn tên vào form đăng nhập. | Hiển thị rõ lỗi `102` (sai mật khẩu), `103` (tên đã tồn tại), `104` (đang đăng nhập ở nơi khác), `105` (sai định dạng). |
| **C-06** | `gui_lobby.py` | • **Thanh Header:** Hiển thị `username`, `ELO`, nút **Hồ sơ (`PROFILE`)**, **Đổi mật khẩu (`CHANGEPASS`)**, **Đăng xuất (`LOGOUT`)**.<br>• **Bảng Người chơi Online:** Gọi `LIST_PLAYERS` khi vào sảnh + nút Làm mới + tự cập nhật khi nhận `STATUS_CHANGE`; hiển thị cột Tên, ELO, Trạng thái (`IDLE`, `IN_ROOM`, `IN_GAME`), nút **Thách đấu (`CHALLENGE`)** (mở dialog chọn `turn_time`: `0`, `15`, `30`, `60`, `120`; chỉ bật với người `IDLE` khác mình).<br>• **Bảng Phòng Chờ:** Gọi `LIST_ROOMS`, hiển thị `room_id`, Chủ phòng, `Số người/2`, Trạng thái (`WAITING`/`PLAYING`), `turn_time`; nút **Tạo phòng** (chọn `turn_time`) và **Vào phòng**. Khi đang `IN_ROOM`: hiện banner đang chờ trong phòng `room_id` + nút **Rời phòng (`LEAVE_ROOM`)**.<br>• **Khu Tìm trận (`FIND_MATCH`) & Đấu Bot (`PLAY_BOT`):**<br>  - Nút **Tìm trận theo ELO** -> khi đang tìm, hiện bộ đếm thời gian tìm trận + nút **Hủy tìm trận (`CANCEL_MATCH`)**, đồng thời **khóa toàn bộ nút Tạo phòng, Vào phòng, Thách đấu, Đấu Bot** đúng quy tắc giao thức!<br>  - Chọn độ khó Bot (`EASY`, `MEDIUM`, `HARD`) + `turn_time` -> nút **Đấu với Bot**.<br>• **Popup Thách đấu:**<br>  - Khi nhận `CHALLENGED`: popup có bộ đếm `30s` + Chấp nhận (`ACCEPT`) / Từ chối (`DECLINE`); tự đóng nếu nhận `CHALLENGE_EXPIRED`.<br>  - Khi gửi `CHALLENGE`: hiện thông báo đang chờ `user` phản hồi; tự đóng khi nhận `CHALLENGE_DECLINED` / `CHALLENGE_EXPIRED` / `GAME_START`.<br>• **Tab Hồ sơ & Lịch sử (`HISTORY`):**<br>  - Profile modal hiển thị riêng số liệu **PvP** (`wins/losses/draws`) và **vs Bot** (`bot_wins/bot_losses/bot_draws`).<br>  - Bảng Lịch sử có **2 tab riêng biệt: `"PvP (Đấu người)"`** (gọi `HISTORY` với `mode: "PVP"`) và **`"vs Bot (Đấu máy)"`** (gọi `HISTORY` với `mode: "BOT"`), kèm nút **Xem lại (`Replay`)** trên mỗi dòng. | Đáp ứng đầy đủ tách tab PvP / vs Bot và khóa nút sảnh khi đang tìm trận. |
| **C-07** | `gui_board.py` | • **Vẽ Bàn cờ 6×7 (`tk.Canvas`):**<br>  - **Ánh xạ tọa độ chuẩn:** `canvas_row = 5 - server_row` (vì server đánh số hàng `0` ở đáy, `5` ở đỉnh!).<br>  - Hiệu ứng hover highlight cột, hiển thị quân mờ gợi ý ở đỉnh/ô sẽ rơi.<br>  - **Chỉ vẽ quân sau khi server xác nhận (`OK` của `MOVE` hoặc `OPP_MOVE`)**; animation rơi quân mượt theo `canvas_row` bằng `after(15, ...)`.<br>  - Highlight nước đi mới nhất và làm nổi bật 4 quân thắng khi kết thúc.<br>• **Thông tin trận & Đồng hồ:** Hiển thị tên 2 bên, màu quân (`RED`/`YELLOW`), badge "Lượt của bạn" / "Lượt đối thủ", đồng hồ đếm ngược `turn_time` (hoặc `"Không giới hạn"` nếu `0`). Đóng băng đồng hồ khi nhận `PAUSED`, chạy tiếp khi nhận `RESUMED`.<br>• **Game Controls:**<br>  - **Đầu hàng (`RESIGN`)**: hộp thoại xác nhận trước khi gửi.<br>  - **Xin hòa (`DRAW_OFFER`)**: vô hiệu hóa khi đang đấu Bot hoặc đang `PAUSED`. Popup khi nhận `DRAW_OFFERED` (Đồng ý / Từ chối), tự đóng nếu một bên vừa đi nước mới.<br>  - **Tạm dừng (`PAUSE_OFFER`) / Tiếp tục (`RESUME`)**: popup khi nhận `PAUSE_OFFERED` (với Bot tự `PAUSED` ngay); khi đang `PAUSED` hiện overlay đếm ngược `60s` + nút `Tiếp tục (RESUME)`, khóa click bàn cờ.<br>  - Nút **Đồng bộ (`SYNC`)** để đồng bộ lại trạng thái bàn cờ khi cần.<br>• **Màn hình Kết thúc (`GAME_OVER`) & Rematch:**<br>  - Hiện kết quả (`WIN`/`LOSS`/`DRAW`), lý do (`CONNECT4`, `BOARD_FULL`, `RESIGN`, `DRAW_AGREED`, `DISCONNECT`, `TIMEOUT`), `elo_delta` và `new_elo`.<br>  - Nút **Đấu lại (`REMATCH`)**, **Về sảnh** (nếu đối thủ đã mời rematch thì gửi `REMATCH_DECLINE` trước khi về sảnh), **Xem lại ván (`gui_replay`)**. Xử lý mượt khi nhận `REMATCH_OFFERED` hoặc `REMATCH_DECLINED` (không bị treo nếu đối thủ thoát).<br>  - Chú ý trường hợp `REMATCH` với Bot mà Bot đi trước (`first: false`): `GAME_START` reset bàn cờ và chờ ngay `OPP_MOVE` nước đầu của Bot! | Không bị lật ngược hàng 0 và hàng 5; không bao giờ cho phép click 2 lần trong 1 lượt khi đang chờ server phản hồi; rematch với Bot đổi màu mượt mà. |
| **C-08** | `gui_replay.py` | • Nhận `game_id`, gửi `GET_GAME`, vẽ bàn cờ 6×7 read-only.<br>• Hiển thị tiêu đề `RED: <tên> vs YELLOW: <tên> — Kết quả: <winner>`, nhãn `"Nước k / tổng"`.<br>• Các nút điều khiển: `|<` (Về 0), `<` (Lùi 1), `Play / Pause` (Tự động thả từng nước mỗi `600ms` bằng `after`), `>` (Tiến 1), `>|` (Đến cuối), `Đóng`.<br>• Làm nổi bật quân vừa thả ở bước `k` và highlight bộ 4 thắng cuộc khi đang ở bước cuối (nếu thắng bằng `CONNECT4`). | Xem lại được cả ván PvP và ván vs Bot, tua đi tua lại không bị lệch trạng thái quân cờ. |

---

## 5. Điểm Giao cắt Quan trọng & Bẫy Tích hợp Cần Tránh (Integration Checklist)

Đây là các điểm dễ phát sinh lỗi nhất khi ghép Server C (`A` + `B`) và Client Python (`C`):

1. **Thứ tự gửi tin trên cùng kết nối:**
   - Khi một nước đi (`MOVE`) dẫn đến kết thúc ván, server **bắt buộc** gửi theo thứ tự:
     1) `OK` cho người đi (`{"type":"OK","id":...,"cmd":"MOVE","col":c,"row":r}`)
     2) `OPP_MOVE` cho đối thủ
     3) `GAME_OVER` cho cả hai.
   - Khi người chơi `REMATCH` với Bot và ván mới Bot cầm `RED` (`first: false` với người chơi), server **bắt buộc** gửi:
     1) `OK` của `REMATCH`
     2) `GAME_START` (`color: "YELLOW"`, `first: false`)
     3) `OPP_MOVE` (nước đi đầu tiên của Bot).
2. **Thứ tự kiểm tra lỗi của `MOVE` trong `match.c`:**
   - Check 1: `is_paused == true` -> `ERR 400 invalid_state`
   - Check 2: Không phải lượt của người gửi -> `ERR 201 not_your_turn`
   - Check 3: Thiếu `col` hoặc `col` không phải integer -> `ERR 101 bad_arguments`
   - Check 4: `col < 0 || col > 6` -> `ERR 202 invalid_column`
   - Check 5: Cột đã đầy 6 quân -> `ERR 203 column_full`
   *(Ghi chú: Không thay đổi bất kỳ trạng thái bàn cờ, đồng hồ hay cờ xin hòa/pause khi `MOVE` trả `ERR`.)*
3. **Hệ tọa độ hàng `0..5`:**
   - `row = 0` là **đáy bàn cờ** (quân đầu tiên rơi xuống nằm ở `row = 0`), `row = 5` là **đỉnh**.
   - Trong lệnh `SYNC`, phần tử `board[0]` là **hàng 5 (đỉnh)**, `board[5]` là **hàng 0 (đáy)**.
   - Trên GUI Canvas, `canvas_row = 5 - server_row`.
4. **Hủy lời mời khi rời `IDLE` & Chéo lời mời:**
   - Bất kỳ hành động nào đưa người chơi rời `IDLE` hoặc vào hàng chờ (`CREATE_ROOM`, `JOIN_ROOM`, `FIND_MATCH`, `PLAY_BOT`, `ACCEPT`, `LOGOUT`, `DISCONNECT`) đều phải gọi đồng thời:
     - `lobby_cancel_challenges_involving(session)` (gửi `CHALLENGE_EXPIRED` cho bên kia)
     - `match_invalidate_rematch_on_leave_idle(session)` (gửi `REMATCH_DECLINED` cho đối thủ cũ nếu họ đang chờ rematch).
5. **Làm sạch Phòng khi vào và kết thúc trận:**
   - Khi khách `JOIN_ROOM`, phòng chuyển sang `ROOM_STATUS_PLAYING` để vẫn hiển thị trong `LIST_ROOMS` là đang chơi (`players: 2`), và bất kỳ ai cố `JOIN_ROOM` sẽ nhận `ERR 402 room_full`.
   - Ngay khi trận kết thúc (`GAME_OVER` hoặc `DISCONNECT`), `lobby_on_match_ended` phải xóa phòng đó khỏi danh sách phòng và đưa cả 2 về `IDLE` (`current_room_id = 0`).

---

## 6. Lộ trình Thực hiện Chi tiết theo Giai đoạn (Milestones M0 – M7)

> Lộ trình chia theo 7 mốc tuần (có thể nén xuống theo deadline môn học thực tế). Mỗi mốc đều có **Mục tiêu tích hợp** cụ thể để 3 thành viên kiểm tra chéo.

### Tuần 0 (M0) — Khởi tạo & Khớp Giao diện Module (Đã xong phần tài liệu nền)
- **Cả nhóm:** Chốt `protocol_ndjson.md`, `protocol_ndjson_en.md`, `server_c/protocol.h`, `database/schema.sql`, `server_c/Makefile`.
- **Việc cần làm ngay để mở Tuần 1:**
  - **A + B:** Tạo file khung `.h` trống (`network.h`, `lobby.h`, `database.h`, `game_engine.h`, `elo.h`, `ai_bot.h`, `match.h`) theo đúng Hợp đồng Mục 3 để cả 2 bên có thể `#include` code độc lập.
  - **C:** Chốt `client_python/requirements.txt`, `protocol_const.py` và cấu trúc thư mục `client_python/`.
- **Mốc kiểm tra M0:** `make check-protocol` pass; `psql -f database/schema.sql` chạy thành công trên máy A và B; Python chạy được cửa sổ `CustomTkinter` trống.

### Tuần 1 (M1) — Hạ tầng Network C, Database Auth & Mock Client
- **A (Hiếu):** `A-01`, `A-02`, `A-03`, `A-04`, `A-05`, `A-06` (`main.c`, `network.[hc]`, khung parser + `PING` + framing `4096B` + `POLLOUT`).
- **B (Hoàng):** `B-01`, `B-02`, `B-03` (`database.c`: đọc env, `PQreset`, `/dev/urandom` + `crypt_r` SHA-512, `db_create_user`, `db_verify_login`, `db_change_password`).
- **C (Hào):** `C-01`, `C-02`, `C-03`, `C-04`, `C-05` (`network_client.py`, `mock_server.py` bản cơ bản, `main.py`, `gui_auth.py`).
- **Mốc kiểm tra M1:**
  1. Dùng `nc localhost 5000` gửi `PING`, dòng JSON hỏng (`ERR 107`), dòng 4097 ký tự (`ERR 108`), tách nửa dòng gửi thành 2 lần `echo`/`nc` -> Server C xử lý mượt không crash.
  2. Unit test DB tạo user, login đúng/sai, chặn `BOT_*`.
  3. GUI `gui_auth.py` đăng nhập/đăng ký thành công vào `mock_server.py`.

### Tuần 2 (M2) — Auth Server, Presence, Phòng Chờ & Game Engine 6×7
- **A (Hiếu):** `A-07` (Auth handlers gắn vào `database.c`), `A-08` (`LIST_PLAYERS`, `STATUS_CHANGE`, `CREATE_ROOM`, `JOIN_ROOM`, `LEAVE_ROOM`, `LIST_ROOMS`).
- **B (Hoàng):** `B-05` (`game_engine.c` + unit test đầy đủ), `B-06` (`elo.c` + unit test).
- **C (Hào):** `C-06` phần Sảnh chờ (`gui_lobby.py`: bảng người chơi realtime, bảng phòng, tạo/vào/rời phòng, profile, đổi mật khẩu, `CHALLENGED` popup) nối với `mock_server.py`.
- **Mốc kiểm tra M2:**
  1. **Tích hợp lần 1 (Auth + Lobby thật):** 2 client Python thật (`gui_auth` + `gui_lobby`) kết nối vào **Server C** của A+B -> Đăng ký 2 tài khoản, đăng nhập (kiểm tra `ERR 104` nếu đăng nhập trùng), thấy nhau trong `LIST_PLAYERS`, tạo phòng và vào phòng nhận `ROOM_JOINED` (chưa cần bàn cờ).
  2. `make test` pass toàn bộ `test_engine` và `test_elo`.

### Tuần 3 (M3) — Thách đấu, Vòng đời Trận đấu Cơ bản & Bàn cờ GUI
- **A (Hiếu):** `A-09` (`CHALLENGE`, `ACCEPT`, `DECLINE`, `CHALLENGE_EXPIRED` 30s, thách đấu chéo), chuyển tiếp lệnh `IN_GAME` sang `match.c`.
- **B (Hoàng):** `B-04` (`db_match_create`, `db_match_finish`, `db_get_profile`), `B-08` phần lõi (`match_create_pvp`, `MOVE`, `OPP_MOVE`, `SYNC`, `turn_timer`, `GAME_OVER`, cập nhật ELO PvP).
- **C (Hào):** `C-07` phần bàn cờ cốt lõi (`gui_board.py`: vẽ 6×7 đúng hệ tọa độ `5-row`, hiệu ứng rơi quân, bộ đếm `turn_time`, popup `GAME_OVER` hiện `elo_delta`).
- **Mốc kiểm tra M3:**
  1. **Tích hợp lần 2 (1 ván PvP trọn vẹn):** 2 người chơi thật dùng GUI Python kết nối Server C -> thách đấu (hoặc vào phòng) -> chơi hết 1 ván Connect Four -> `GAME_OVER` hiển thị người thắng, ELO cập nhật trong PostgreSQL và hiện đúng trên `PROFILE`.
  2. Test hết giờ (`TIMEOUT`) xử thua chuẩn xác.

### Tuần 4 (M4) — Game Controls, Rematch, History & Replay (Hoàn thành Tiêu chí Cơ bản)
- **A (Hiếu):** `A-10` phần `HISTORY` & `GET_GAME` handlers, `A-11` (`lobby_on_disconnect` xử lý sạch mọi trạng thái).
- **B (Hoàng):** `B-04` phần `db_get_history` (lọc `PVP`/`BOT`) & `db_get_game`, hoàn thiện `B-08` (`RESIGN`, `DRAW_*`, `PAUSE_*`/`RESUME` 60s bù giờ, `REMATCH`/`REMATCH_DECLINE`, `DISCONNECT` xử thua).
- **C (Hào):** Hoàn thiện `C-07` (nút Resign, Draw, Pause/Resume + overlay 60s, Rematch flow), hoàn thiện `C-06` phần Lịch sử 2 tab (`PvP` / `vs Bot`), làm hoàn chỉnh `C-08` (`gui_replay.py`).
- **Mốc kiểm tra M4 (Core Feature Complete):**
  - Chơi hết 1 ván có Pause/Resume -> Xin hòa hoặc Đầu hàng -> Đấu lại (đổi màu `RED`/`YELLOW`) -> Vào `HISTORY` mở `Replay` xem lại từng nước từ đầu đến cuối trên Server C + PostgreSQL thật!

### Tuần 5 (M5) — Tính năng Nâng cao: ELO Matchmaking & AI Bot 3 Cấp độ
- **A (Hiếu):** Hoàn thiện `A-10` (`FIND_MATCH`, `CANCEL_MATCH`, ghép cặp trong `lobby_tick`, `PLAY_BOT`).
- **B (Hoàng):** `B-07` (`ai_bot.c` 3 mức `EASY`/`MEDIUM`/`HARD` với benchmark `<= 200ms`), gắn `match_create_bot`, Bot auto-pause, Bot `REMATCH` đổi màu (Bot đi trước gửi `OPP_MOVE`), lưu lịch sử và ELO Cách A (`>= 0`).
- **C (Hào):** Hoàn thiện `C-06` & `C-07` cho `FIND_MATCH` (khóa nút sảnh khi đang tìm, nút Hủy tìm trận), chọn Bot `EASY`/`MEDIUM`/`HARD` + `turn_time`, tab `"vs Bot"` trong `HISTORY` & `PROFILE`, chơi Rematch với Bot khi Bot đi trước (`RED`).
- **Mốc kiểm tra M5 (All Features Complete):**
  - Chạy song song 2 cặp PvP ghép qua `FIND_MATCH` và 1 người chơi đánh với `BOT_HARD` -> kiểm tra client PvP không bị đứng màn hình khi `BOT_HARD` đang suy nghĩ; kiểm tra thua Bot `elo_delta = 0`, thắng `BOT_MEDIUM` cộng đúng ELO và hiện trong tab `"vs Bot"`.

### Tuần 6 (M6) — Kiểm thử Toàn diện, Tối ưu Bộ nhớ & Feature Freeze
- **A + B + C:** Viết và chạy toàn bộ bộ test trong `server_c/tests/` và `tests_integration/`.
- Chạy `valgrind --leak-check=full` với Server C qua kịch bản 11 phiên mẫu + 32 trường hợp biên.
- Chạy load test 50 client đồng thời (`test_load_50_clients.py`).
- Rà soát UX/UI trên Linux (2 máy cùng mạng LAN), sửa các lỗi hiển thị và edge case cuối cùng.
- **Mốc kiểm tra M6:** **Feature Freeze** — 0 memory leak trên `valgrind`, 100% test script pass, demo LAN ổn định.

### Tuần 7 (M7) — Tài liệu, Báo cáo, Slide & Quay Video Demo
- **Cả nhóm:**
  - Cập nhật `README.md` (nếu có chỉnh sửa lệnh chạy).
  - Hoàn thiện báo cáo kỹ thuật, cập nhật slide bảo vệ (kiến trúc, NDJSON framing, `poll()`, DB schema, Minimax Alpha-Beta, demo).
  - Quay video demo luồng đầy đủ + chuẩn bị kịch bản demo trực tiếp khi chấm.

---

## 7. Kế hoạch Kiểm thử Toàn diện (Testing & QA Matrix)

| Cấp độ | Thành phần / Kịch bản cần test | Cách thực hiện & Công cụ | Owner |
|---|---|---|---|
| **Unit Test (C)** | • `game_engine`: thắng ngang, dọc, 2 đường chéo, biên bàn cờ, hòa 42 nước, thả cột đầy, xuất 6 chuỗi `SYNC` từ hàng 5 xuống 0.<br>• `elo`: kiểm tra công thức PvP và Bot Cách A đúng từng số nguyên.<br>• `ai_bot`: thắng ngay 1 nước, chặn đối thủ 1 nước, benchmark `HARD` < `200ms` ở giữa ván.<br>• `protocol.h`: kiểm tra tất cả inline helper (`protocol_is_valid_*`, state matrix, cross-challenge).<br>• `network` framing: nửa dòng, 3 dòng dính nhau, `\r\n`, dòng 4096B hợp lệ, dòng 4097B -> `ERR 108` và hồi phục ở dòng tiếp theo. | `server_c/tests/` (`make test`) | **B** (Engine, ELO, Bot)<br>**A** (Framing, Helpers) |
| **Integration Test (Protocol)** | • Toàn bộ **11 phiên mẫu** (Mục 8.1 → 8.11 của `protocol_ndjson.md`).<br>• Toàn bộ **32 trường hợp biên** (Mục 7.1): sai trạng thái (`400`), `LOGIN` trùng (`104`/`400`), đăng nhập/đăng ký `BOT_*` (`102`/`103`), JSON hỏng (`107`), line > 4096B (`108`), thách đấu chéo, tự thách đấu (`304`), challenge timeout 30s, `FIND_MATCH` khóa lệnh khác, pause 60s auto-resume, `RESUME` bù giờ, `MOVE` lỗi `201`/`202`/`203`/`101`/`400`, thoát lúc chờ `REMATCH`, `GET_GAME` `404`, DB down trả `500`. | Script Python socket tự động (`tests_integration/`) + `nc localhost 5000 \| jq -c .` | **A + B** |
| **Memory & Resource** | • Chạy server qua 20 ván (PvP, Bot, timeout, disconnect, malformed JSON) rồi gửi `SIGINT` -> đảm bảo 0 memory leak, không rò rỉ file descriptor, `PGresult` và `cJSON` được giải phóng đủ. | `valgrind --leak-check=full --show-leak-kinds=all ./connect4_server` | **A + B** |
| **Load & Concurrency** | • 50 client kết nối đồng thời, đăng nhập, `LIST_PLAYERS`, `FIND_MATCH` ghép thành nhiều ván song song + các ván đánh `BOT_HARD`. Đo độ trễ phản hồi `PING` của client khác <= 250ms. | `tests_integration/test_load_50_clients.py` | **A + B** |
| **GUI & LAN E2E** | • Chạy Server C trên máy A, 2 Client Python trên máy B và C trong cùng mạng LAN.<br>• Kiểm tra bằng tay toàn bộ trải nghiệm người dùng, animation, đồng hồ, ngắt Wi-Fi/đóng cửa sổ đột ngột giữa trận, xem lại Replay. | Thử nghiệm thực tế 2-3 máy | **C** (chủ trì) + **A + B** |

---

## 8. Đối chiếu Tiêu chí Chấm điểm & Definition of Done

### 8.1 Đối chiếu Yêu cầu Đề bài (`General Requirement.txt`)

| Hạng mục chấm điểm | Thang điểm | Giải pháp kỹ thuật của Nhóm 11 | Phụ trách chính |
|---|---:|---|---|
| **Stream handling** | 1 | Buffer đọc từng kết nối, tách `\n`, xử lý dính/tách gói TCP, drop dòng > 4096B (`ERR 108`) | **A** (`network.c`) |
| **Socket I/O trên server** | 2 | Non-blocking TCP socket + I/O multiplexing `poll()`, non-blocking write buffer với `POLLOUT` | **A** (`network.c`, `main.c`) |
| **Account registration & management** | 2 | `REGISTER`, `CHANGEPASS`, `PROFILE`, lưu PostgreSQL với SHA-512 `crypt()` + salt ngẫu nhiên | **A + B** (`lobby.c`, `database.c`) |
| **Login & session management** | 2 | `LOGIN`, `LOGOUT`, chặn login trùng (`ERR 104`), heartbeat `PING` 15s / timeout 45s | **A** (`lobby.c`) |
| **List of ready players** | 2 | `LIST_PLAYERS` (tối đa 40, ưu tiên `IDLE`) + push event realtime `STATUS_CHANGE` | **A** (`lobby.c`) |
| **Send a challenge** | 2 | `CHALLENGE` (chọn `turn_time`), chặn tự thách đấu/trùng/chéo | **A** (`lobby.c`) |
| **Accept / Decline a challenge** | 1 | `ACCEPT`, `DECLINE`, `CHALLENGE_EXPIRED` sau 30s hoặc khi rời `IDLE` | **A** (`lobby.c`) |
| **Transmit move information** | 2 | `MOVE` -> `OK` (`col`, `row`) -> `OPP_MOVE` -> `SYNC` đồng bộ 6 hàng | **A + B** (`lobby.c`, `match.c`) |
| **Validate move legality** | 1–3 | Kiểm tra `PAUSED`, đúng lượt (`201`), kiểu int (`101`), cột `0..6` (`202`), cột đầy (`203`) | **B** (`match.c`, `game_engine.c`) |
| **Determine game result** | 1 | Kiểm tra thắng 4 hướng (ngang, dọc, 2 chéo) & hòa đầy 42 ô | **B** (`game_engine.c`) |
| **Log game data** | 1 | Lưu `matches` (tạo lúc `GAME_START`) và toàn bộ `match_moves` trong transaction | **B** (`database.c`) |
| **Transmit game results & logs** | 2 | `GAME_OVER` kèm `result`, `reason`, `elo_delta`, `new_elo`; `HISTORY` tách tab `PVP`/`BOT` | **A + B** (`match.c`, `lobby.c`, `database.c`) |
| **Save game info & enable replay** | 2 | `GET_GAME` trả danh sách `moves` từ DB + màn hình `gui_replay.py` tua từng bước | **B + C** (`database.c`, `gui_replay.py`) |
| **Scoring system (ELO)** | 1–3 | ELO K=32 (khởi đầu 1200) cho PvP & quy tắc bảo vệ ELO Cách A khi đấu Bot | **B** (`elo.c`) |
| **Offer resignation / draw** | 1 | `RESIGN`, `DRAW_OFFER` / `DRAW_ACCEPT` / `DRAW_DECLINE`, `DISCONNECT` xử thua | **B + C** (`match.c`, `gui_board.py`) |
| **Request rematch** | 1 | `REMATCH` / `REMATCH_DECLINE`, tự đổi màu `RED`/`YELLOW`, xử lý đối thủ thoát giữa chừng | **B + C** (`match.c`, `gui_board.py`) |
| **Advanced features** | 2–10 | Bot AI 3 cấp độ (Minimax + Alpha-Beta), Matchmaking ELO tự động, Phòng chờ, `turn_time` tùy chọn, Pause/Resume 60s bù giờ | **B + A + C** |
| **Graphical User Interface (GUI)** | 3 | Giao diện `CustomTkinter` đầy đủ Auth, Lobby realtime, Bàn cờ 6×7 có animation & timer, Profile/History 2 tab, Replay | **C** (`client_python/`) |

### 8.2 Định nghĩa "Hoàn thành" (Definition of Done)

Một module hoặc tính năng chỉ được tính là **Hoàn thành** khi thỏa mãn cả 5 điều kiện sau:
1. Biên dịch sạch với `gcc -Wall -Wextra -std=c11` không có cảnh báo (warning) đối với C, hoặc chạy sạch không lỗi traceback đối với Python.
2. Đúng 100% đặc tả `protocol_ndjson.md` và vượt qua các phiên mẫu + edge case liên quan.
3. Có unit test hoặc integration test kiểm chứng; code C chạy qua `valgrind` không báo rò rỉ bộ nhớ.
4. Giao diện Python hiển thị và phản hồi chính xác cả trường hợp thành công lẫn trường hợp nhận `ERR` / mất kết nối.
5. Được kiểm tra chéo bởi thành viên còn lại (đặc biệt các điểm chạm A ↔ B và Server ↔ C) trước khi merge vào `main`.
