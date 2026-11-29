# Kế hoạch Chuẩn bị Báo cáo Tiến độ Lần 2 — Full System Design (Nhóm 11)

**Môn học:** Lập trình mạng (Network Programming — HUST)  
**Đề tài:** Connect Four Online (NDJSON v2.1 over TCP)  
**Tài liệu liên kết:** [`PLAN.md`](PLAN.md) · [`protocol_ndjson.md`](protocol_ndjson.md) · [`server_c/protocol.h`](server_c/protocol.h) · [`database/schema.sql`](database/schema.sql)

---

## 1. "Full Design" ở Báo cáo Tiến độ Lần 2 yêu cầu những gì?

* **Báo cáo Lần 1 (`Connect-Four-Group-11.pdf`):** Mới dừng ở mức **Proposal / Ý tưởng (WHAT & WHY)** — giới thiệu luật chơi, danh sách tính năng dự kiến, công nghệ lựa chọn và 1 ví dụ JSON đơn giản.
* **Báo cáo Lần 2 (Full System Design — HOW):** Đòi hỏi thiết kế kỹ thuật hoàn chỉnh từ tầng socket TCP, khung bản tin, máy trạng thái, cấu trúc RAM, lược đồ PostgreSQL cho tới từng màn hình UI — **chi tiết đến mức nhìn vào tài liệu là cả 3 thành viên code được ngay mà không phải tự suy đoán**.

### Bảng kiểm 8 Trụ cột Bắt buộc của Bản Full Design

| # | Hạng mục Full Design | Nội dung giảng viên kiểm tra | Đã có sẵn | Việc cần làm thêm cho Báo cáo 2 | Phụ trách |
|:-:|---|---|:-:|---|---|
| **1** | **Kiến trúc Hệ thống & Cơ chế I/O Đồng thời** | • **Server C:** Đơn luồng `poll()`, socket `O_NONBLOCK`, `recv_buf[8192]` tách dòng `\n`, `send_buf` động bật/tắt `POLLOUT`, đồng hồ `CLOCK_MONOTONIC`, đóng trễ `conn->closing`.<br>• **Client Python:** Tách 2 luồng (`Main UI Thread` ↔ `queue.Queue` + `after(50ms)` ↔ `Daemon Reader Thread` + `Lock` ghi + `PING 15s`). | ✅ Đã chốt trong `PLAN.md` | Đưa sơ đồ vòng lặp `poll()` + buffer đọc/ghi (Mục 2.1 bên dưới) lên Slide & `Group11.docx` | **A (Hiếu)** |
| **2** | **Đặc tả Giao thức Tầng Ứng dụng (Full Protocol)** | • Quy tắc framing NDJSON v2.1 (`<= 4096B`), phân biệt `OK`/`ERR` (echo `id`) với Push Event (không `id`).<br>• Đầy đủ **31 lệnh Client**, **17 sự kiện Server**, **22 mã lỗi (`100`..`500`)**. | ✅ **100%** (`protocol_ndjson.md`, `protocol.h`) | Tóm tắt thành bảng 6 nhóm lệnh + bảng mã lỗi đưa lên Slide; đính kèm đặc tả đầy đủ | **A (Hiếu)** |
| **3** | **Máy Trạng thái (State Machine)** | • Sơ đồ chuyển trạng thái `CONNECTED` → `IDLE` ↔ `IN_ROOM` → `IN_GAME` → `IDLE` → `CLOSED`.<br>• Ma trận lệnh hợp lệ theo từng trạng thái + các cờ khóa (`is_searching_match`, `is_paused`, `rematch_available`). | ✅ **100%** (Mục 4 `protocol_ndjson.md`) | Xuất sơ đồ trạng thái (Mục 2.2) đưa vào Slide & `Group11.docx` | **A (Hiếu)** |
| **4** | **Sơ đồ Tuần tự Gói tin (Sequence Diagrams)** | • **5 sơ đồ tuần tự** chỉ rõ từng gói JSON giữa `Client 1 ↔ Server C ↔ PostgreSQL ↔ Client 2` cho cả luồng chuẩn và luồng lỗi/mất mạng. | ✅ Đã dựng sẵn đủ 5 sơ đồ ở Mục 2.4 | Xuất hình 5 sơ đồ ở Mục 2.4 đưa vào Slide & `Group11.docx` | **A + B** |
| **5** | **Thiết kế Cơ sở dữ liệu (ERD & Schema Vật lý)** | • Sơ đồ **ERD** 3 bảng `users`, `matches`, `match_moves` (`PK`, `FK`, `CHECK`, `INDEX`).<br>• Tài khoản seed `BOT_*`, băm mật khẩu `crypt_r` SHA-512 + salt `/dev/urandom`, biên Transaction lúc kết thúc ván. | ✅ **100%** (`database/schema.sql` + ERD Mục 2.3) | Chạy `schema.sql` trên PostgreSQL thật + đưa sơ đồ ERD Mục 2.3 vào Slide & `Group11.docx` | **B (Hoàng)** |
| **6** | **Thiết kế Module, Struct RAM & Thuật toán** | • Sơ đồ 7 file `.h` phía C & 5 module Python.<br>• Các struct trong RAM (`ClientConn`, `ClientSession`, `Match`, `ProtocolBoardState`).<br>• 3 thuật toán: Kiểm tra 4 quân thắng $O(1)$, tính ELO $K=32$ (PvP & Cách A vs Bot + cửa sổ tìm trận), Bot Minimax Alpha-Beta ($\le 150\text{ms}$). | 🟡 Đã có chữ ký trong `PLAN.md` Mục 3.2 | Tạo thật đủ 7 file `.h` trong `server_c/` + trình bày công thức/thuật toán lên Slide | **B (Hoàng)** |
| **7** | **Thiết kế Giao diện & Luồng Màn hình (UI Wireframes)** | • Sơ đồ chuyển màn hình (Screen Flow) + **Hình ảnh Wireframe/Mockup của đủ 4 màn hình** (`Auth`, `Lobby`, `Board 6×7`, `Replay`) và các Popup (`CHALLENGED`, `PAUSED`, `GAME_OVER`). | ❌ **Đang thiếu hình ảnh** | Dựng khung `CustomTkinter` tĩnh (hoặc Figma) theo bố cục Mục 2.5 rồi chụp màn hình đưa vào Slide | **C (Hào)** |
| **8** | **Prototype / Demo Bước đầu** *(Điểm cộng lớn)* | • Minh chứng thiết kế hoàn toàn chạy được trên thực tế (không chỉ nằm trên giấy). | 🟡 Đã có `protocol.h`, `Makefile`, `schema.sql` | Demo ngắn 2 phút: PostgreSQL đã tạo bảng + Server C chạy `poll()` bắt `PING`/tách dòng qua `nc` + khung GUI Python chuyển được 4 màn hình | **Cả nhóm** |

---

## 2. Bộ Sơ đồ Thiết kế Chuẩn (Xuất Trực tiếp sang Slide & Báo cáo Word)

> [!TIP]
> Có thể mở file này trực tiếp trong VS Code / GitHub / Mermaid Live Editor (`mermaid.live`) để xuất các sơ đồ dưới đây ra ảnh PNG/SVG độ phân giải cao chèn vào `Connect-Four-Group-11.odp` và `Group11.docx`.

### 2.1 Kiến trúc Xử lý Đồng thời I/O (Server `poll()` Loop & Client 2-Thread Queue)

```mermaid
flowchart TB
    subgraph ClientPy["Python Client Process (2 Threads)"]
        UI["Main Tkinter Thread: gui_auth / gui_lobby / gui_board / gui_replay"]
        LOCK["send_lock (threading.Lock) + auto-increment id"]
        PING["15s Heartbeat Timer (from TCP connect)"]
        READER["Daemon Reader Thread: recv(4096) -> byte buffer -> split '\\n'"]
        QUEUE["recv_queue (queue.Queue)"]

        UI -- "send_command()" --> LOCK
        PING -- "PING" --> LOCK
        READER -- "json.loads() / DISCONNECTED" --> QUEUE
        QUEUE -- "root.after(50ms)" --> UI
    end

    subgraph ServerC["C11 Server Process (Single-Threaded Event Loop)"]
        POLL["poll(fds, nfds, 250ms) + CLOCK_MONOTONIC"]
        ACCEPT["listen_fd POLLIN -> accept() loop + O_NONBLOCK"]
        RBUF["ClientConn.recv_buf[8192]: frame '\\n', guard >4096B (ERR 108)"]
        DISPATCH["lobby_on_line(): cJSON_Parse -> check id/type -> state matrix"]
        HANDLERS["Handlers: Auth / Lobby / Challenge / Room / Match / Bot AI"]
        WBUF["ClientConn.send_buf (16KB..128KB) + dynamic POLLOUT toggle"]
        TIMERS["Tick Timers: 45s idle, 30s challenge, matchmaking, turn & 60s pause"]
        REAP["network_reap_closing(): safe deferred socket & session cleanup"]

        POLL --> ACCEPT
        POLL -- "POLLIN" --> RBUF --> DISPATCH --> HANDLERS --> WBUF
        POLL -- "POLLOUT" --> WBUF
        POLL --> TIMERS --> REAP
    end

    PG[("PostgreSQL 16 (users, matches, match_moves)")]

    LOCK == "TCP Port 5000 (NDJSON v2.1)" ==> RBUF
    WBUF == "TCP Port 5000 (OK / ERR / Push Events)" ==> READER
    HANDLERS <-->|"libpq PQexecParams + Transaction"| PG
```

### 2.2 Sơ đồ Máy Trạng thái Kết nối (Connection State Machine)

```mermaid
stateDiagram-v2
    [*] --> CONNECTED : TCP accept() (PING 15s active, 45s idle timeout)
    CONNECTED --> CONNECTED : REGISTER / LOGIN failed (ERR 102, 103, 104, 105)
    CONNECTED --> IDLE : LOGIN OK

    state IDLE {
        [*] --> FreeLobby
        FreeLobby --> SearchingMatch : FIND_MATCH (locks room/challenge/bot cmds)
        SearchingMatch --> FreeLobby : CANCEL_MATCH
    }

    IDLE --> IN_ROOM : CREATE_ROOM (status = WAITING)
    IN_ROOM --> IDLE : LEAVE_ROOM

    IN_ROOM --> IN_GAME : Guest JOIN_ROOM (DB insert OK -> GAME_START)
    IDLE --> IN_GAME : ACCEPT challenge (DB insert OK -> GAME_START)
    IDLE --> IN_GAME : FIND_MATCH paired (DB insert OK -> GAME_START)
    IDLE --> IN_GAME : PLAY_BOT (DB insert OK -> GAME_START)
    IDLE --> IN_GAME : REMATCH agreed (swap RED/YELLOW -> GAME_START)

    state IN_GAME {
        [*] --> ActiveTurn
        ActiveTurn --> PausedState : PAUSE_ACCEPT (or Bot auto-accept, max 60s)
        PausedState --> ActiveTurn : RESUME / 60s elapsed (compensate turn_start_time)
    }

    IN_GAME --> IDLE : GAME_OVER (CONNECT4, BOARD_FULL, RESIGN, DRAW_AGREED, TIMEOUT, DISCONNECT)
    CONNECTED --> [*] : EOF / 45s timeout
    IDLE --> [*] : LOGOUT / EOF / 45s timeout
    IN_ROOM --> [*] : LOGOUT / EOF / 45s timeout (delete room)
    IN_GAME --> [*] : LOGOUT / EOF / 45s timeout (forfeit DISCONNECT)
```

### 2.3 Sơ đồ Thiết kế Cơ sở Dữ liệu Vật lý (PostgreSQL ERD)

```mermaid
erDiagram
    USERS ||--o{ MATCHES : "red_id"
    USERS ||--o{ MATCHES : "yellow_id"
    MATCHES ||--o{ MATCH_MOVES : "match_id (ON DELETE CASCADE)"

    USERS {
        serial id PK
        varchar_16 username UK "3..16 [A-Za-z0-9_], BOT_* seeded"
        text password_hash "SHA-512 $6$salt$hash (NULL for Bots)"
        integer elo "Default 1200 (800/1200/1600 for Bots)"
        integer wins "PvP wins"
        integer losses "PvP losses"
        integer draws "PvP draws"
        integer bot_wins "vs Bot wins"
        integer bot_losses "vs Bot losses"
        integer bot_draws "vs Bot draws"
        boolean is_bot "FALSE for humans, TRUE for Bots"
        timestamptz created_at
    }

    MATCHES {
        serial id PK "Authoritative game_id"
        integer red_id FK
        integer yellow_id FK
        integer turn_time "0 or 5..120s"
        boolean is_bot_match
        varchar_6 winner "RED, YELLOW, DRAW"
        varchar_12 reason "CONNECT4, BOARD_FULL, RESIGN, DRAW_AGREED, DISCONNECT, TIMEOUT"
        integer red_elo_delta
        integer yellow_elo_delta
        timestamptz started_at
        timestamptz ended_at "NULL while playing; indexed with red_id & yellow_id"
    }

    MATCH_MOVES {
        integer match_id PK,FK
        smallint move_no PK "1..42"
        smallint col "0..6"
    }
```

### 2.4 Năm Sơ đồ Tuần tự Cốt lõi (5 Core Sequence Diagrams)

#### Sơ đồ 1: Đăng ký, Đăng nhập Bảo mật & Chặn Đăng nhập Trùng (`ERR 102` trước `ERR 104`)

```mermaid
sequenceDiagram
    autonumber
    participant C1 as "Client 1 (Socket fd=5)"
    participant C2 as "Client 2 (Socket fd=6)"
    participant S as "C Server (lobby.c)"
    participant DB as "PostgreSQL (users)"

    C1->>S: {"type":"REGISTER","id":1,"user":"hieu","pass":"123456"}
    S->>DB: INSERT INTO users (username, password_hash=$6$...)
    DB-->>S: INSERT OK
    S-->>C1: {"type":"OK","id":1,"cmd":"REGISTER"}

    C1->>S: {"type":"LOGIN","id":2,"user":"hieu","pass":"123456"}
    S->>DB: SELECT id, password_hash, elo, is_bot WHERE username='hieu'
    DB-->>S: id=4, hash_match=true, elo=1200
    Note over S: Check active sessions -> not online yet -> state = IDLE
    S-->>C1: {"type":"OK","id":2,"cmd":"LOGIN","elo":1200}

    C2->>S: {"type":"LOGIN","id":1,"user":"hieu","pass":"wrongpass"}
    S->>DB: Verify password first -> mismatch!
    S-->>C2: {"type":"ERR","id":1,"code":102,"reason":"bad_credentials"}

    C2->>S: {"type":"LOGIN","id":2,"user":"hieu","pass":"123456"}
    S->>DB: Verify password first -> valid!
    Note over S: Check active sessions -> 'hieu' already online on fd=5!
    S-->>C2: {"type":"ERR","id":2,"code":104,"reason":"already_logged_in"}
```

#### Sơ đồ 2: Thách đấu (DB-First) → Đánh Cờ → Thắng 4 Quân & Transaction Kết thúc Ván

```mermaid
sequenceDiagram
    autonumber
    participant C1 as "Client 1 (hieu - RED)"
    participant S as "C Server (lobby + match)"
    participant DB as "PostgreSQL"
    participant C2 as "Client 2 (hao - YELLOW)"

    C1->>S: {"type":"CHALLENGE","id":4,"user":"hao","turn_time":30}
    S-->>C1: {"type":"OK","id":4,"cmd":"CHALLENGE"}
    S-->>C2: {"type":"CHALLENGED","from":"hieu"}

    C2->>S: {"type":"ACCEPT","id":2,"user":"hieu"}
    S->>DB: INSERT INTO matches (red_id, yellow_id, turn_time, false) RETURNING id
    DB-->>S: game_id = 7
    S-->>C2: {"type":"OK","id":2,"cmd":"ACCEPT"}
    Note over S: lobby_on_match_started -> both IN_GAME + broadcast STATUS_CHANGE
    S-->>C1: {"type":"GAME_START","game_id":7,"opponent":"hao","color":"RED","first":true,"turn_time":30}
    S-->>C2: {"type":"GAME_START","game_id":7,"opponent":"hieu","color":"YELLOW","first":false,"turn_time":30}

    C1->>S: {"type":"MOVE","id":5,"col":3}
    Note over S: Check not paused, RED turn, int col, 0..6, not full -> drop (col=3,row=0)
    S-->>C1: {"type":"OK","id":5,"cmd":"MOVE","col":3,"row":0}
    S-->>C2: {"type":"OPP_MOVE","col":3,"row":0}

    Note over C1,C2: ... Luân phiên thả quân cho đến nước thắng của C1 ...

    C1->>S: {"type":"MOVE","id":11,"col":3}
    S-->>C1: {"type":"OK","id":11,"cmd":"MOVE","col":3,"row":3}
    S-->>C2: {"type":"OPP_MOVE","col":3,"row":3}
    S->>DB: BEGIN -> UPDATE matches -> INSERT match_moves -> UPDATE users ELO -> COMMIT
    DB-->>S: COMMIT OK
    Note over S: lobby_on_match_ended -> both IDLE + save ProtocolRematchState
    S-->>C1: {"type":"GAME_OVER","game_id":7,"result":"WIN","reason":"CONNECT4","elo_delta":16,"new_elo":1216}
    S-->>C2: {"type":"GAME_OVER","game_id":7,"result":"LOSS","reason":"CONNECT4","elo_delta":-16,"new_elo":1184}
```

#### Sơ đồ 3: Tạm dừng Bù giờ (`PAUSE`/`RESUME`), Đầu hàng (`RESIGN`) & Đấu lại Đổi màu (`REMATCH`)

```mermaid
sequenceDiagram
    autonumber
    participant C1 as "Client 1 (RED)"
    participant S as "C Server (match.c)"
    participant DB as "PostgreSQL"
    participant C2 as "Client 2 (YELLOW)"

    C1->>S: {"type":"PAUSE_OFFER","id":20}
    S-->>C1: {"type":"OK","id":20,"cmd":"PAUSE_OFFER"}
    S-->>C2: {"type":"PAUSE_OFFERED"}
    C2->>S: {"type":"PAUSE_ACCEPT","id":15}
    S-->>C2: {"type":"OK","id":15,"cmd":"PAUSE_ACCEPT"}
    Note over S: is_paused = true, pause_start_time = t0 (freeze turn clock, max 60s)
    S-->>C1: {"type":"PAUSED"}
    S-->>C2: {"type":"PAUSED"}

    C1->>S: {"type":"RESUME","id":21}
    Note over S: is_paused = false, turn_start_time += (now - t0)
    S-->>C1: {"type":"OK","id":21,"cmd":"RESUME"}
    S-->>C1: {"type":"RESUMED"}
    S-->>C2: {"type":"RESUMED"}

    C2->>S: {"type":"RESIGN","id":16}
    S-->>C2: {"type":"OK","id":16,"cmd":"RESIGN"}
    S->>DB: Transaction save RESIGN + ELO
    S-->>C1: {"type":"GAME_OVER","game_id":7,"result":"WIN","reason":"RESIGN","elo_delta":16,"new_elo":1216}
    S-->>C2: {"type":"GAME_OVER","game_id":7,"result":"LOSS","reason":"RESIGN","elo_delta":-16,"new_elo":1184}

    C1->>S: {"type":"REMATCH","id":22}
    S-->>C1: {"type":"OK","id":22,"cmd":"REMATCH"}
    S-->>C2: {"type":"REMATCH_OFFERED"}
    C2->>S: {"type":"REMATCH","id":17}
    S->>DB: INSERT INTO matches (red=C2, yellow=C1, same turn_time) RETURNING id=8
    S-->>C2: {"type":"OK","id":17,"cmd":"REMATCH"}
    S-->>C1: {"type":"GAME_START","game_id":8,"opponent":"hao","color":"YELLOW","first":false,"turn_time":30}
    S-->>C2: {"type":"GAME_START","game_id":8,"opponent":"hieu","color":"RED","first":true,"turn_time":30}
```

#### Sơ đồ 4: Đấu với Bot AI (`PLAY_BOT`), Bảo vệ ELO Cách A & `REMATCH` khi Bot Cầm `RED`

```mermaid
sequenceDiagram
    autonumber
    participant C1 as "Human Player"
    participant S as "C Server (match.c + ai_bot.c)"
    participant DB as "PostgreSQL"

    C1->>S: {"type":"PLAY_BOT","id":10,"difficulty":"HARD","turn_time":30}
    S->>DB: INSERT INTO matches (red=C1, yellow=BOT_HARD, is_bot_match=true) RETURNING id=12
    S-->>C1: {"type":"OK","id":10,"cmd":"PLAY_BOT"}
    S-->>C1: {"type":"GAME_START","game_id":12,"opponent":"BOT_HARD","color":"RED","first":true,"turn_time":30}

    C1->>S: {"type":"MOVE","id":11,"col":3}
    S-->>C1: {"type":"OK","id":11,"cmd":"MOVE","col":3,"row":0}
    Note over S: bot_choose_move(HARD) -> Alpha-Beta Iterative Deepening <= 150ms -> col=3, row=1
    S-->>C1: {"type":"OPP_MOVE","col":3,"row":1}

    Note over C1,S: ... Giả sử người chơi thua BOT_HARD -> Option A: elo_delta = max(0, raw) = 0 ...
    S->>DB: Save match + moves + increment bot_losses (elo unchanged)
    S-->>C1: {"type":"GAME_OVER","game_id":12,"result":"LOSS","reason":"CONNECT4","elo_delta":0,"new_elo":1200}

    C1->>S: {"type":"REMATCH","id":19}
    S->>DB: INSERT INTO matches (red=BOT_HARD, yellow=C1, is_bot_match=true) RETURNING id=13
    S-->>C1: {"type":"OK","id":19,"cmd":"REMATCH"}
    S-->>C1: {"type":"GAME_START","game_id":13,"opponent":"BOT_HARD","color":"YELLOW","first":false,"turn_time":30}
    Note over S: Bot holds RED (moves first) -> immediately compute & send opening move!
    S-->>C1: {"type":"OPP_MOVE","col":3,"row":0}
```

#### Sơ đồ 5: Xử lý Ngoại lệ Stream TCP (`ERR 108`), Lỗi DB (`ERR 500`) & Mất Kết nối Giữa Ván (`DISCONNECT`)

```mermaid
sequenceDiagram
    autonumber
    participant C1 as "Client 1"
    participant S as "C Server (network + lobby + match)"
    participant DB as "PostgreSQL"
    participant C2 as "Client 2"

    Note over C1,S: 1) Dòng vượt quá 4096 byte không có '\n'
    C1->>S: [5000 bytes without newline] + "\n"
    S-->>C1: {"type":"ERR","id":null,"code":108,"reason":"line_too_long"}
    Note over S: Discard until '\n', connection stays alive for next command!

    Note over C1,DB: 2) Lỗi PostgreSQL khi bắt đầu trận (DB-First Protection)
    C2->>S: {"type":"ACCEPT","id":5,"user":"hieu"}
    S->>DB: INSERT INTO matches ... -> CONNECTION FAILED & PQreset failed!
    S-->>C2: {"type":"ERR","id":5,"code":500,"reason":"server_error"}
    Note over S: Both C1 & C2 remain safely in IDLE (no ghost IN_GAME state!)

    Note over C1,C2: 3) Đang trong ván (IN_GAME) mà C1 rớt mạng hoặc im lặng >= 45s
    C1--xS: Socket EOF / 45s timeout -> conn->closing = true
    Note over S: network_reap_closing() -> lobby_on_disconnect(C1) -> match_on_disconnect(C1)
    S->>DB: Save winner=C2, reason='DISCONNECT', update ELO
    S-->>C2: {"type":"GAME_OVER","game_id":14,"result":"WIN","reason":"DISCONNECT","elo_delta":16,"new_elo":1216}
    S-->>C2: {"type":"STATUS_CHANGE","user":"hieu","status":"OFFLINE"}
```

---

### 2.5 Luồng Màn hình & Bố cục Wireframe 4 Màn hình UI (Dành cho Thành viên C dựng & chụp ảnh)

```mermaid
flowchart LR
    AUTH["1. Màn hình Auth (gui_auth.py)"]
    LOBBY["2. Màn hình Sảnh Chờ (gui_lobby.py)"]
    MODAL["Modal: Profile & History 2 Tab (PvP / vs Bot)"]
    BOARD["3. Màn hình Bàn Cờ 6x7 (gui_board.py)"]
    REPLAY["4. Màn hình Xem Lại (gui_replay.py)"]

    AUTH -- "LOGIN OK" --> LOBBY
    LOBBY -- "LOGOUT / Mất mạng" --> AUTH
    LOBBY <--> MODAL
    LOBBY -- "GAME_START" --> BOARD
    BOARD -- "Về Sảnh" --> LOBBY
    BOARD -- "REMATCH -> GAME_START" --> BOARD
    BOARD -- "Xem Replay" --> REPLAY
    MODAL -- "Xem Replay (GET_GAME)" --> REPLAY
    REPLAY -- "Đóng" --> LOBBY
```

**Checklist bố cục 4 khung màn hình `CustomTkinter` cần chụp cho Slide:**
1. **`gui_auth.py` (Cửa sổ Đăng nhập / Đăng ký):**
   - Thanh nhập `Server Host` (`127.0.0.1`) và `Port` (`5000`).
   - Tab hoặc nút chuyển đổi **Đăng nhập** ↔ **Đăng ký**, ô `Username`, `Password`, dòng báo lỗi màu đỏ dưới nút bấm.
2. **`gui_lobby.py` (Sảnh chính chia 2 cột + Header):**
   - **Header trên cùng:** Tên người chơi, badge điểm `ELO: 1200`, nút `Hồ sơ & Lịch sử`, `Đổi mật khẩu`, `Đăng xuất`.
   - **Cột trái (Người chơi Online):** Bảng `Tên | ELO | Trạng thái (Rảnh / Trong phòng / Đang chơi) | Nút Thách đấu`.
   - **Cột phải trên (Phòng chờ):** Bảng `Mã phòng | Chủ phòng | Số người (1/2) | Thời gian lượt | Vào phòng` + nút `Tạo phòng`.
   - **Cột phải dưới (Chế độ nhanh):** Khung **Tìm trận tự động theo ELO** (có đồng hồ đếm giây khi đang tìm + nút `Hủy`) và khung **Đấu với Bot AI** (Dropdown `Dễ (800)` / `Trung bình (1200)` / `Khó (1600)` + `Thời gian lượt` + nút `Chơi ngay`).
   - **2 Popup/Modal đi kèm:** Popup nhận lời thách đấu đếm ngược `30s` (`Chấp nhận` / `Từ chối`) và Modal **Hồ sơ & Lịch sử** chia 2 tab rõ rệt: `Đấu Người (PvP)` và `Đấu Máy (vs Bot)` có nút `Xem lại` ở từng dòng.
3. **`gui_board.py` (Bàn cờ Thi đấu 6×7):**
   - **Thanh thông tin 2 người chơi:** Trái `RED (Đi trước) - hieu (1200)` · Giữa `Đồng hồ đếm ngược: 24s` · Phải `YELLOW - hao (1200)`.
   - **Giữa màn hình:** Canvas xanh dương 7 cột × 6 hàng tròn, đánh dấu ô vừa rơi và nối sáng 4 quân thắng.
   - **Thanh điều khiển dưới:** Nút `Tạm dừng (Pause)`, `Xin hòa (Draw)`, `Đầu hàng (Resign)`, `Đồng bộ (Sync)`.
   - **2 lớp phủ (Overlay/Popup):** Overlay mờ `Ván đấu đang tạm dừng (còn 48s) — [Tiếp tục]` và Popup kết thúc ván `CHIẾN THẮNG! (+16 ELO -> 1216)` với 3 nút: `Đấu lại`, `Xem lại ván`, `Về sảnh`.
4. **`gui_replay.py` (Trình Xem lại Ván đấu):**
   - Tiêu đề: `Ván #7: hieu (RED) vs hao (YELLOW) — Kết quả: RED thắng` + Nhãn `Nước đi: 5 / 9`.
   - Bàn cờ 6×7 chỉ đọc + Thanh nút tua ở đáy: `[ |< Đầu ]  [ < Lùi ]  [ ▶ Tự chạy ]  [ Tiến > ]  [ Cuối >| ]  [ Đóng ]`.

---

## 3. Dàn ý Chi tiết Bộ Slide Báo cáo Tiến độ Lần 2 (16–18 Slides)

| Slide | Tiêu đề Slide | Nội dung cốt lõi trên Slide | Người soạn & trình bày |
|:-:|---|---|---|
| **1** | Trang bìa | Connect Four Online — Báo cáo Tiến độ Lần 2 (Full System Design) — Nhóm 11 | Cả nhóm |
| **2** | Tổng quan Tiến độ Lần 1 → Lần 2 | Những gì đã chốt 100%: Giao thức v2.1, DB Schema, Hợp đồng 7 module C, Prototype khung | **C (Hào)** |
| **3** | Kiến trúc Tổng thể Hệ thống | Mô hình Authoritative Server: Python GUI ⇄ TCP NDJSON Port 5000 ⇄ C11 Server ⇄ PostgreSQL | **A (Hiếu)** |
| **4** | Thiết kế I/O Phía Server C | Vòng lặp đơn luồng `poll()`, Non-blocking TCP, Stream Framing `4096B`, `POLLOUT` Write Buffer & `closing` | **A (Hiếu)** |
| **5** | Thiết kế Đa luồng Phía Client Python | Sơ đồ `Reader Thread` + `send_lock` + `PING 15s` giao tiếp bất đồng bộ với `CustomTkinter` qua `Queue` | **C (Hào)** |
| **6** | Giao thức Ứng dụng NDJSON v2.1 | Cấu trúc lệnh (`id`), phản hồi (`OK`/`ERR`), Push Event (không `id`) & phân loại 31 lệnh / 17 sự kiện | **A (Hiếu)** |
| **7** | Hệ thống Mã lỗi & Bảo vệ Biên | Bảng phân lớp mã lỗi (`1xx` Cú pháp/Auth, `2xx` Nước đi, `3xx` Thách đấu, `4xx` Trạng thái, `500` DB) & 32 Edge Cases | **A (Hiếu)** |
| **8** | Máy Trạng thái Kết nối | Sơ đồ `CONNECTED` → `IDLE` ↔ `IN_ROOM` → `IN_GAME` (Mục 2.2) & cơ chế khóa lệnh khi `FIND_MATCH` / `PAUSED` | **A (Hiếu)** |
| **9** | Sequence 1: Auth & Session | Luồng `REGISTER`, `LOGIN` (kiểm tra mật khẩu trước khi chặn trùng phiên `ERR 104`), `PING` 15s / Timeout 45s | **A (Hiếu)** |
| **10** | Sequence 2: Vòng đời Ván đấu | Luồng `CHALLENGE`/`ACCEPT` → DB-first `INSERT matches` → `GAME_START` → `MOVE`/`OPP_MOVE` → Transaction `GAME_OVER` | **B (Hoàng)** |
| **11** | Sequence 3: Controls & Sự cố | Luồng `PAUSE`/`RESUME` bù giờ 60s, `REMATCH` đổi màu, rớt mạng giữa ván (`DISCONNECT`) & lỗi DB (`ERR 500`) | **B (Hoàng)** |
| **12** | Thiết kế CSDL PostgreSQL (ERD) | Sơ đồ ERD 3 bảng `users`, `matches`, `match_moves` (Mục 2.3), băm `crypt_r` SHA-512, seed 3 Bot & Index | **B (Hoàng)** |
| **13** | Kiến trúc Module C & Struct RAM | Sơ đồ phụ thuộc 7 header `.h` và chi tiết `ClientConn`, `ClientSession`, `Match`, `ProtocolBoardState` | **B (Hoàng)** |
| **14** | Thiết kế Thuật toán Cốt lõi | Kiểm tra thắng 4 vector hướng, công thức ELO $K=32$ (PvP & Cách A vs Bot), Bot AI Alpha-Beta ($\le 150\text{ms}$) | **B (Hoàng)** |
| **15** | Luồng Màn hình & Wireframe (1/2) | Sơ đồ Screen Flow + Giao diện thực tế màn hình `Auth` và `Lobby` (kèm Modal Profile/History 2 tab) | **C (Hào)** |
| **16** | Wireframe Giao diện (2/2) | Giao diện thực tế màn hình `Game Board 6×7` (kèm Popup `PAUSED`/`GAME_OVER`) và `Match Replay` | **C (Hào)** |
| **17** | Demo Thực tế Prototype Bước đầu | Trình diễn trực tiếp: DB PostgreSQL thật + Server C chạy `poll()` xử lý lệnh từ `nc` + Khung GUI `CustomTkinter` | **Cả nhóm** |
| **18** | Lộ trình Triển khai Tiếp theo | Kế hoạch hoàn thành MVP chấm điểm (M2 → M4), tính năng nâng cao (M5) và kiểm thử Valgrind/LAN (M6) | **C (Hào)** |

---

## 4. Kế hoạch Hành động 5–7 Ngày Trước Buổi Báo cáo Lần 2

### Phân việc cụ thể cho 3 thành viên

1. **Thành viên A — Trần Trung Hiếu:**
   - Viết `server_c/network.h`, `server_c/lobby.h` và code chạy thật phần lõi `main.c` + `network.c` (`A-01` → `A-04` + phản hồi `PING` / bắt lỗi JSON `107` / tràn dòng `108`) để có **Server C chạy thật** khi demo.
   - Xuất các sơ đồ Mục 2.1, 2.2, 2.4 (Sơ đồ 1 & 5) và hoàn thiện **Slides 3, 4, 6, 7, 8, 9** + phần nội dung tương ứng trong `Group11.docx`.

2. **Thành viên B — Nguyễn Đức Hoàng:**
   - Viết đủ 5 file header còn lại (`database.h`, `game_engine.h`, `elo.h`, `ai_bot.h`, `match.h`) khớp `PLAN.md` Mục 3.2 để `make` biên dịch trơn tru.
   - Cài PostgreSQL, chạy `database/schema.sql`, chụp ảnh `\dt` và `SELECT id, username, elo, is_bot FROM users;` chứng minh CSDL đã sẵn sàng.
   - Xuất sơ đồ ERD Mục 2.3, Sequence 2, 3, 4 và hoàn thiện **Slides 10, 11, 12, 13, 14** + phần nội dung tương ứng trong `Group11.docx`.

3. **Thành viên C — Phạm Song Hào:**
   - Dựng khung giao diện `CustomTkinter` cho đủ 4 màn hình (`gui_auth.py`, `gui_lobby.py`, `gui_board.py`, `gui_replay.py`) theo đúng checklist Mục 2.5 + `mock_server.py` gọn nhẹ để bấm chuyển qua lại giữa các màn hình.
   - Chụp ảnh sắc nét cả 4 màn hình + các popup, hoàn thiện **Slides 2, 5, 15, 16, 18** và đồng bộ thẩm mỹ toàn bộ file slide thuyết trình.

### Kịch bản Demo 2 Phút "Ăn Điểm Tuyệt Đối" ở Slide 17
1. **Giây 00–30 (Database):** Mở terminal gõ `psql -d connect_four -c "SELECT id, username, elo, is_bot FROM users;"` chiếu bảng PostgreSQL đã khởi tạo sẵn 3 tài khoản Bot.
2. **Giây 30–75 (Server C `poll()` & Stream Framing):** Chạy `./connect4_server` ở terminal 1; mở 2 cửa sổ `nc localhost 5000` kết nối đồng thời, gửi `{"type":"PING","id":1}` nhận `OK`, gửi JSON gãy nhận `ERR 107` mà kết nối không bị đứt.
3. **Giây 75–120 (Client GUI Prototype):** Mở ứng dụng Python `CustomTkinter`, lướt nhanh qua 4 màn hình `Đăng nhập` → `Sảnh chờ` → `Bàn cờ 6×7` → `Replay` để giảng viên thấy toàn bộ thiết kế UI đã thành hình rõ ràng.
