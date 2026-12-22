# Tài liệu Giải thích Chi tiết Toàn bộ Function — Phần Thành viên A (Trần Trung Hiếu)

Tài liệu này giải thích **từ đầu đến cuối tất cả các hàm (cả `static` nội bộ lẫn API public)** trong các file chương trình do **Thành viên A** phụ trách:

1. `server_c/src/main.c` — Entry point & vòng lặp `poll()`
2. `server_c/include/network.h` & `server_c/src/network.c` — Tầng Network TCP non-blocking, NDJSON framing, `POLLOUT` buffer & deferred close
3. `server_c/include/lobby.h` & `server_c/src/lobby.c` — State machine, pre-dispatch guard, Auth, Room, Challenge, Matchmaking, Routing & Weak Stubs
4. `server_c/tests/test_protocol.c` — Unit test cho `protocol.h`
5. `server_c/tests/test_framing_and_lobby.c` — Integration test loopback TCP cho Edge Cases `#01`–`#18`

---

## 0. Tổng quan Luồng Chạy của Server (Phần A)

Toàn bộ server chạy **đơn luồng (single-threaded)** với kiến trúc hướng sự kiện xoay quanh `poll()`:

```text
main()
  ├─ Khởi tạo signal (SIGPIPE=IGN, SIGINT/SIGTERM), DB, TCP listen socket, lobby, match
  └─ while (g_running):
       1. network_poll_once(250)      ──► accept() client mới -> lobby_on_connect()
                                      ──► POLLOUT -> flush_send_buf()
                                      ──► POLLIN  -> handle_recv() -> process_incoming_bytes()
                                                  -> tách từng dòng '\n' -> lobby_on_line()
       2. lobby_tick(now)             ──► kiểm tra timeout 45s, hết hạn challenge 30s, ghép cặp ELO
       3. match_tick_timers(now)      ──► kiểm tra timeout lượt / tự resume pause (phần B)
       4. network_reap_closing()      ──► duyệt các kết nối có closing == true:
                                          gọi lobby_on_disconnect(), close(fd), free(send_buf)
```

**Ba nguyên tắc thiết kế cốt lõi cần nhớ khi bảo vệ:**
1. **Deferred Close (`conn->closing`):** Khi lỗi `recv`/`send`, timeout `45s`, hoặc xong `LOGOUT`, code **không** gọi `close(fd)` hay giải phóng `ClientSession` ngay lập tức (tránh Use-After-Free và đệ quy đóng vòng). Chỉ bật `conn->closing = true`, cuối vòng lặp `network_reap_closing()` mới dọn 1 lần duy nhất.
2. **Strict Takes-Ownership ở `network_send_ok()`:** Hàm này **luôn tự gọi `cJSON_Delete(extra_fields)`** trên mọi nhánh thoát. Người gọi truyền `extra` vào rồi tuyệt đối không `cJSON_Delete` lại.
3. **DB-First khi tạo trận (`JOIN_ROOM`, `ACCEPT`, `PLAY_BOT`, `FIND_MATCH`):** `lobby.c` không đổi state sang `IN_GAME` trước, mà chuyển thẳng cho `match_create_pvp()` / `match_create_bot()`. Chỉ khi DB tạo `game_id` thành công, `match.c` mới gọi ngược `lobby_on_match_started()` để chuyển state.

---

## 1. File `server_c/src/main.c`

| Biến toàn cục | Ý nghĩa |
|---|---|
| `static volatile sig_atomic_t g_running = 1;` | Cờ duy trì vòng lặp chính; dùng `volatile sig_atomic_t` để an toàn khi thay đổi trong signal handler. |

### 1.1 `handle_stop_signal(int sig)` *(dòng 23–26)*
* **Loại:** `static void`
* **Chức năng:** Signal handler cho `SIGINT` (Ctrl+C) và `SIGTERM`.
* **Hoạt động:** Đặt `g_running = 0` để vòng lặp `while (g_running)` thoát tự nhiên sau lượt `poll()` hiện tại, giúp giải phóng sạch socket và bộ nhớ.

### 1.2 `main(int argc, char **argv)` *(dòng 28–88)*
* **Loại:** `int`
* **Chức năng:** Điểm vào chương trình, khởi tạo toàn bộ hệ thống và chạy event loop.
* **Luồng xử lý từng bước:**
  1. **Xác định cổng lắng nghe:** Mặc định `PROTOCOL_DEFAULT_PORT` (`5000`); cho phép ghi đè theo thứ tự ưu tiên: biến môi trường `CONNECT4_PORT`, sau đó là tham số dòng lệnh `argv[1]` (kiểm tra hợp lệ `1..65535`).
  2. **Cài đặt signal:**
     * `signal(SIGPIPE, SIG_IGN)`: Bỏ qua `SIGPIPE` để server không bị crash khi gửi dữ liệu vào socket client đã đóng ngang.
     * `sigaction(SIGINT / SIGTERM)` trỏ tới `handle_stop_signal`.
  3. **Khởi tạo Database:** Nạp `database/db_config.env` (`db_load_env`), gọi `db_connect(&db)`. Nếu thành công thì gọi `db_cleanup_incomplete_matches(&db)` để dọn các trận dở dang từ lần chạy trước; nếu lỗi thì in cảnh báo và vẫn tiếp tục (hỗ trợ chạy với weak stub).
  4. **Khởi tạo Network, Lobby, Match:** Gọi `network_init(port)` (nếu lỗi thì đóng DB và thoát mã `1`), sau đó `lobby_init(&db)` và `match_init_all(&db)`.
  5. **Vòng lặp chính (`while (g_running)`):**
     * `network_poll_once(250)`: Chờ sự kiện I/O tối đa 250ms.
     * `now = monotonic_sec()`: Lấy thời gian đơn điệu (không bị ảnh hưởng khi hệ thống đổi giờ NTP).
     * `lobby_tick(now)`: Quét timeout 45s, challenge 30s, ghép cặp ELO.
     * `match_tick_timers(now)`: Quét timer trong trận.
     * `network_reap_closing()`: Đóng & giải phóng tất cả kết nối có `closing == true`.
  6. **Tắt sạch (Graceful shutdown):** Gọi `network_shutdown()` và `db_close(&db)`, trả `0`.

---

## 2. File `server_c/include/network.h` & `server_c/src/network.c`

### Cấu trúc dữ liệu & Biến toàn cục
* `ClientConn` (`network.h:23–36`): Lưu trạng thái mỗi kết nối TCP gồm `fd`, `active`, buffer đọc `recv_buf[PROTOCOL_RECV_BUF_SIZE]` + `recv_len` + cờ `discarding_oversized`, buffer ghi động `send_buf`/`send_len`/`send_cap`, cờ `close_after_flush`, cờ `closing`, `last_active_time`, và con trỏ `void *user_data` trỏ tới `ClientSession *`.
* `g_listen_fd`: Socket lắng nghe TCP (`-1` khi chưa mở).
* `g_bound_port`: Cổng thực tế đã bind (hữu ích khi test truyền `port = 0` để OS tự cấp cổng trống).
* `g_conns[MAX_CLIENTS]`: Mảng tĩnh tối đa `256` kết nối đồng thời.

### 2.1 `network_trace_enabled(void)` *(dòng 26–33)*
* **Loại:** `static bool`
* **Chức năng:** Kiểm tra biến môi trường `CONNECT4_TRACE` (cache 1 lần duy nhất) xem có bật chế độ in log toàn bộ gói tin NDJSON ra `stdout` hay không (`!= "0"` và không rỗng).

### 2.2 `network_trace_log(const char *dir, const ClientConn *conn, const char *line)` *(dòng 35–46)*
* **Loại:** `static void`
* **Chức năng:** Nếu trace đang bật, in dòng log dạng `[C->S fd=5 hieu    ] {...}` hoặc `[S->C fd=5 -       ] {...}` và `fflush(stdout)`. Dùng để debug/demo luồng NDJSON theo thời gian thực.

### 2.3 `monotonic_sec(void)` *(dòng 48–54)*
* **Loại:** `int64_t` *(Public API)*
* **Chức năng:** Trả về số giây từ đồng hồ đơn điệu `clock_gettime(CLOCK_MONOTONIC, &ts)` (fallback `time(NULL)` nếu syscall lỗi). Đảm bảo mọi bộ đếm timeout (45s, 30s, matchmaking, turn timer) không bị nhảy sai khi hệ thống chỉnh giờ.

### 2.4 `set_nonblocking(int fd)` *(dòng 56–60)*
* **Loại:** `static bool`
* **Chức năng:** Lấy cờ hiện tại bằng `fcntl(fd, F_GETFL, 0)` rồi bật `O_NONBLOCK` bằng `F_SETFL`. Đảm bảo mọi lệnh `accept()`, `recv()`, `send()` không bao giờ làm treo vòng lặp `poll()` đơn luồng.

### 2.5 `reset_conn_slot(ClientConn *conn)` *(dòng 62–66)*
* **Loại:** `static void`
* **Chức năng:** Xóa trắng toàn bộ struct `ClientConn` về `0` và đặt `conn->fd = -1`.

### 2.6 `network_init(uint16_t port)` *(dòng 68–119)*
* **Loại:** `bool` *(Public API)*
* **Chức năng:** Khởi tạo socket TCP lắng nghe trên cổng `port`.
* **Luồng xử lý:**
  1. Nếu `g_listen_fd >= 0` (đang chạy), gọi `network_shutdown()` trước.
  2. Reset toàn bộ mảng `g_conns[0..MAX_CLIENTS-1]`.
  3. Tạo socket IPv4 `AF_INET / SOCK_STREAM`.
  4. Bật `SO_REUSEADDR` (tránh lỗi `Address already in use` khi restart server nhanh).
  5. Đặt `O_NONBLOCK` bằng `set_nonblocking(fd)`.
  6. `bind()` vào `INADDR_ANY:port` và `listen(fd, 128)`.
  7. Gọi `getsockname()` để lưu cổng thực tế vào `g_bound_port` (rất quan trọng khi test truyền `port = 0`).

### 2.7 `network_get_bound_port(void)` *(dòng 121–123)*
* **Loại:** `uint16_t` *(Public API)*
* **Chức năng:** Trả về cổng TCP thực tế mà server đang lắng nghe (`g_bound_port`).

### 2.8 `network_get_conn(int index)` *(dòng 125–128)*
* **Loại:** `ClientConn *` *(Public API)*
* **Chức năng:** Trả về con trỏ tới phần tử `&g_conns[index]` nếu `0 <= index < MAX_CLIENTS`, ngược lại trả `NULL`. Được `lobby.c` dùng trong `find_conn_slot()` và `lobby_tick()` (quét timeout 45s).

### 2.9 `flush_send_buf(ClientConn *conn)` *(dòng 130–156)*
* **Loại:** `static bool`
* **Chức năng:** Đẩy dữ liệu đang nằm trong `conn->send_buf` ra socket TCP không chặn.
* **Luồng xử lý:**
  * Lặp `while (conn->send_len > 0)` gọi `send(conn->fd, ..., MSG_NOSIGNAL)`:
    * `n > 0`: Dịch phần chưa gửi lên đầu buffer bằng `memmove`, giảm `send_len`.
    * `EINTR`: Thử lại ngay.
    * `EAGAIN` / `EWOULDBLOCK`: Bộ đệm kernel đã đầy -> dừng vòng lặp (lượt `poll()` kế tiếp sẽ tự bật `POLLOUT` vì `send_len > 0`).
    * Lỗi khác: Đặt `conn->closing = true`, trả `false`.
  * Nếu gửi sạch (`send_len == 0`) và đang có cờ `close_after_flush == true` (trường hợp `LOGOUT`) -> đặt `conn->closing = true` để đóng kết nối sạch sẽ ở cuối vòng lặp.

### 2.10 `network_send_line(ClientConn *conn, const char *json_str)` *(dòng 158–199)*
* **Loại:** `bool` *(Public API)*
* **Chức năng:** Nối 1 chuỗi JSON + ký tự `\n` vào `conn->send_buf` rồi cố gắng gửi ngay qua `flush_send_buf()`.
* **Luồng xử lý:**
  1. Từ chối nếu `conn` không hợp lệ, đang `closing`, hoặc đã bật `close_after_flush`.
  2. Kiểm tra kích thước cần `needed = send_len + len + 1`. Nếu vượt `SEND_BUF_MAX_CAP` (`128 KB`) -> client đọc quá chậm (slow consumer) -> đánh dấu `conn->closing = true`, trả `false`.
  3. Nếu `needed > send_cap`: Nhân đôi `send_cap` (khởi đầu `16 KB`, tối đa `128 KB`) và `realloc`. Nếu `realloc` thất bại -> `conn->closing = true`.
  4. `memcpy` chuỗi JSON + `'\n'`, ghi log trace `"S->C"`, gọi `flush_send_buf(conn)`.

### 2.11 `network_send_json(ClientConn *conn, const cJSON *obj)` *(dòng 201–208)*
* **Loại:** `bool` *(Public API)*
* **Chức năng:** Chuyển đối tượng `cJSON` thành chuỗi JSON 1 dòng không khoảng trắng thừa (`cJSON_PrintUnformatted`), gửi bằng `network_send_line()`, rồi giải phóng chuỗi bằng `cJSON_free()`. Không giải phóng `obj`.

### 2.12 `network_send_ok(ClientConn *conn, int64_t cmd_id, const char *cmd, cJSON *extra_fields)` *(dòng 210–243)*
* **Loại:** `bool` *(Public API)*
* **Chức năng:** Đóng gói và gửi phản hồi chuẩn `{"type":"OK","id":<cmd_id>,"cmd":"<cmd>", ...extra_fields}`.
* **Quy tắc sở hữu bộ nhớ:** Luôn gọi `cJSON_Delete(extra_fields)` trên **mọi đường thoát** (kể cả khi `conn == NULL` hay `cJSON_CreateObject()` lỗi). Khi `extra_fields` là object hợp lệ, hàm nhân bản từng cặp key-value (`cJSON_Duplicate`) vào `root`, xóa `extra_fields`, gửi `root`, rồi xóa `root`.

### 2.13 `network_send_err(ClientConn *conn, int64_t cmd_id, bool has_id, ProtocolErrorCode code)` *(dòng 245–263)*
* **Loại:** `bool` *(Public API)*
* **Chức năng:** Đóng gói và gửi phản hồi lỗi chuẩn `{"type":"ERR","id":<cmd_id|null>,"code":<code>,"reason":"<reason>"}`.
* **Chi tiết:** Nếu `has_id == false` (ví dụ JSON hỏng `#04`, dòng > 4096B `#03`) thì gắn `"id": null`; ngược lại echo đúng `cmd_id`. Trường `reason` lấy từ `protocol_error_code_to_reason(code)`.

### 2.14 `network_request_close(ClientConn *conn)` *(dòng 265–272)*
* **Loại:** `void` *(Public API)*
* **Chức năng:** Yêu cầu đóng kết nối sau khi gửi hết dữ liệu (dùng cho `LOGOUT` — Edge Case `#10`).
* **Hoạt động:** Nếu `send_len == 0` (đã đẩy hết gói `OK LOGOUT` ra socket), đặt luôn `conn->closing = true`; nếu vẫn còn byte chờ gửi trong `send_buf`, đặt `conn->close_after_flush = true` (sẽ không nhận thêm `POLLIN` và tự chuyển `closing = true` ngay khi `POLLOUT` flush xong).

### 2.15 `handle_accept(int64_t now)` *(dòng 274–318)*
* **Loại:** `static void`
* **Chức năng:** Chấp nhận tất cả kết nối mới đang chờ trên `g_listen_fd`.
* **Luồng xử lý:**
  * Lặp `accept()` cho đến khi gặp `EAGAIN`/`EWOULDBLOCK` (nhận hết các client đến đồng thời trong 1 lần `poll()`).
  * Đặt `O_NONBLOCK` cho `cfd`.
  * Tìm slot trống trong `g_conns[]`; nếu đầy `MAX_CLIENTS` (`256`) thì `close(cfd)` ngay.
  * Khởi tạo `ClientConn`, cấp phát `send_buf` `16 KB`, gán `last_active_time = now`, và gọi `lobby_on_connect(conn, now)`.

### 2.16 `process_incoming_bytes(ClientConn *conn, const char *data, size_t len, int64_t now)` *(dòng 320–383)*
* **Loại:** `static void`
* **Chức năng:** Bộ tách khung dòng **NDJSON Framing** — xử lý trọn vẹn Edge Cases `#01` (tách gói), `#02` (dính nhiều gói + `\r\n`), `#03` (dòng đúng 4096B hợp lệ vs >= 4097B trả `ERR 108` và tự hồi phục ở dòng kế).
* **Luồng xử lý:**
  1. **Nếu đang ở trạng thái `discarding_oversized`:** Tìm `'\n'` đầu tiên bằng `memchr`. Chưa thấy -> bỏ hết chunk và `return`; thấy -> tắt `discarding_oversized`, dịch `offset` qua `'\n'` để xử lý dòng mới kế tiếp.
  2. **Tìm `'\n'` trong phần còn lại:**
     * **Có `'\n'`:** Tính `total_with_nl = conn->recv_len + chunk_len + 1`.
       * Nếu `> PROTOCOL_MAX_LINE_LEN` (`4096`): Xóa `recv_len = 0`, gửi `ERR 108` (`has_id = false`), bỏ qua dòng lỗi và xử lý tiếp phần sau `'\n'`.
       * Nếu hợp lệ: Ghép `recv_buf` + chunk mới vào `line_buf`, reset `recv_len = 0`, cắt `'\r'` cuối (nếu là `\r\n`), thêm `'\0'`. Nếu dòng không rỗng -> ghi trace `"C->S"` và gọi `lobby_on_line(conn, line_buf, now)`.
     * **Chưa có `'\n'`:**
       * Nếu `conn->recv_len + rem >= PROTOCOL_MAX_LINE_LEN` (`4096`, nghĩa là dù byte kế tiếp là `'\n'` thì dòng cũng >= 4097B): Xóa `recv_len = 0`, bật `discarding_oversized = true`, gửi ngay `ERR 108` (`has_id = false`) và `return`.
       * Ngược lại: Nối dữ liệu vào cuối `conn->recv_buf` để đợi các lần `recv()` sau.

### 2.17 `handle_recv(ClientConn *conn, int64_t now)` *(dòng 385–402)*
* **Loại:** `static void`
* **Chức năng:** Đọc toàn bộ dữ liệu sẵn có trên socket non-blocking `conn->fd`.
* **Hoạt động:** Lặp `recv(conn->fd, tmp, 4096, 0)`:
  * `n > 0`: Cập nhật `last_active_time = now` rồi gọi `process_incoming_bytes()`.
  * `n == 0`: Client đóng kết nối (EOF) -> đặt `conn->closing = true`.
  * `n < 0`: `EINTR` thì đọc tiếp, `EAGAIN`/`EWOULDBLOCK` thì thoát vòng lặp, lỗi khác thì đặt `conn->closing = true`.

### 2.18 `network_poll_once(int timeout_ms)` *(dòng 404–472)*
* **Loại:** `void` *(Public API)*
* **Chức năng:** Thực hiện 1 chu kỳ ghép kênh I/O `poll()`.
* **Luồng xử lý:**
  1. Dựng mảng `struct pollfd fds[MAX_CLIENTS + 1]` và bảng ánh xạ `conn_map[]`:
     * `fds[0]` là `g_listen_fd` lắng nghe `POLLIN`.
     * Với mỗi kết nối đang `active && !closing`: đăng ký `POLLIN` (trừ khi đang `close_after_flush`), và **chỉ đăng ký `POLLOUT` khi `send_len > 0`** (tránh lỗi busy-loop 100% CPU!).
  2. Gọi `poll(fds, nfds, timeout_ms)`. Nếu `<= 0` thì thoát.
  3. Lấy `now = monotonic_sec()`.
  4. Nếu `fds[0]` có `POLLIN` -> gọi `handle_accept(now)`.
  5. Duyệt các client fd sẵn sàng:
     * `POLLERR | POLLNVAL` -> `c->closing = true`.
     * `POLLOUT` -> `flush_send_buf(c)`.
     * `POLLIN` -> `handle_recv(c, now)`.
     * `POLLHUP` -> `c->closing = true`.

### 2.19 `network_reap_closing(void)` *(dòng 474–486)*
* **Loại:** `void` *(Public API)*
* **Chức năng:** Thu dọn an toàn (Deferred Close Reaper) tất cả kết nối có `active && closing` ở cuối mỗi vòng `poll()`.
* **Thứ tự giải phóng:** `lobby_on_disconnect(c)` -> `close(c->fd)` -> `free(c->send_buf)` -> `reset_conn_slot(c)`.

### 2.20 `network_shutdown(void)` *(dòng 488–505)*
* **Loại:** `void` *(Public API)*
* **Chức năng:** Dọn sạch toàn bộ client đang kết nối (gọi `lobby_on_disconnect`, `close`, `free`, `reset_conn_slot`), đóng `g_listen_fd` và đặt `g_bound_port = 0`. Đảm bảo Valgrind báo 0 leak khi nhấn Ctrl+C.

---

## 3. File `server_c/include/lobby.h` & `server_c/src/lobby.c`

### Cấu trúc dữ liệu & Biến toàn cục
* `ClientSession` (`lobby.h:52–63`): Đại diện cho 1 phiên người chơi, gắn 1-1 với `ClientConn` theo cùng chỉ số slot (`g_sessions[i]` ↔ `g_conns[i]`): gồm `conn`, `active`, `user_id`, `username`, `elo`, `state` (`CONNECTED`/`IDLE`/`IN_ROOM`/`IN_GAME`), `current_room_id`, `current_match_index`, `lobby_state`, `rematch`.
* `LobbyRoom` (`lobby.c:39–45`): Đại diện cho 1 phòng chờ (`active`, `room_id`, `host`, `status` `WAITING`/`PLAYING`, `turn_time_sec`).
* Biến toàn cục: `g_db`, `g_sessions[MAX_CLIENTS]`, `g_rooms[MAX_ROOMS]`, `g_next_room_id = 1`.

---

### 3A. Các hàm Helper nội bộ (`static`)

#### 1. `find_conn_slot(const ClientConn *conn)` *(dòng 52–60)*
Tìm chỉ số `0..MAX_CLIENTS-1` của `conn` trong mảng kết nối của tầng `network` để ánh xạ 1-1 sang `g_sessions[idx]`.

#### 2. `find_room_by_id(int room_id)` *(dòng 62–70)*
Tìm `LobbyRoom *` đang `active` có `room_id` khớp; trả `NULL` nếu không tồn tại hoặc `room_id <= 0`.

#### 3. `delete_room_by_id(int room_id)` *(dòng 72–77)*
Tìm phòng theo `room_id` và xóa trắng (`memset`) để trả lại slot phòng trống.

#### 4. `client_state_to_player_status(ClientState st)` *(dòng 79–86)*
Ánh xạ enum trạng thái nội bộ (`CLIENT_STATE_IDLE`/`IN_ROOM`/`IN_GAME`) sang trạng thái hiển thị (`PLAYER_STATUS_IDLE`/`IN_ROOM`/`IN_GAME`/`OFFLINE`).

#### 5. `extract_exact_int64(const cJSON *item, int64_t *out_val)` *(dòng 88–98)*
Trích xuất số nguyên 64-bit chính xác từ trường JSON: kiểm tra `cJSON_IsNumber`, `isfinite`, nằm trong phạm vi số nguyên chính xác của `double` (`±2^53 - 1`), và `(double)v == d` (từ chối số thập phân như `3.5`).

#### 6. `extract_string_field(const cJSON *obj, const char *key)` *(dòng 100–104)*
Lấy trường chuỗi `key` (phân biệt hoa/thường) từ JSON object; trả `NULL` nếu thiếu hoặc không phải kiểu string.

#### 7. `extract_optional_turn_time(const cJSON *obj, int *out_turn_time)` *(dòng 106–121)*
Lấy trường tùy chọn `"turn_time"`: nếu không truyền -> mặc định `30s` (`PROTOCOL_DEFAULT_TURN_TIME_SEC`); nếu có truyền -> phải là số nguyên và hợp lệ theo `protocol_is_valid_turn_time()` (`0` hoặc `5..120`).

#### 8. `send_challenge_expired_event(ClientSession *target, const char *other_user)` *(dòng 123–133)*
Tạo và gửi push event `{"type":"CHALLENGE_EXPIRED","user":"<other_user>"}` tới `target` (nếu còn kết nối và chưa `closing`).

#### 9. `lobby_cancel_challenges_involving(ClientSession *session)` *(dòng 135–163)*
Hủy **mọi lời thách đấu liên quan** tới `session` khi người chơi rời `IDLE` (vào phòng, tìm trận, vào ván, logout/disconnect — Edge Case `#17`):
1. Nếu `session` đang gửi thách đấu đi -> xóa cờ và gửi `CHALLENGE_EXPIRED` cho người nhận.
2. Duyệt toàn bộ `g_sessions[]`: nếu có ai đang thách đấu `session` -> xóa cờ của họ và gửi `CHALLENGE_EXPIRED` cho họ.

#### 10. `clear_session_identity(ClientSession *session)` *(dòng 165–171)*
Xóa trắng thông tin phiên (nhưng giữ lại con trỏ `conn` và đặt `current_match_index = -1`). Dùng trong `perform_session_cleanup()` để đảm bảo idempotent giữa `LOGOUT` và `lobby_on_disconnect()`.

#### 11. `perform_session_cleanup(ClientSession *session)` *(dòng 300–330)*
Hàm dọn dẹp phiên dùng chung cho cả `LOGOUT` và rớt mạng (`lobby_on_disconnect`) theo đúng 7 bước trong `PLAN.md` (`A-11`):
1. Hủy mọi challenge liên quan (`lobby_cancel_challenges_involving`).
2. Tắt `is_searching_match`.
3. Nếu đã đăng nhập -> gọi `match_invalidate_rematch_on_leave_idle(session)`.
4. Nếu đang `IN_ROOM` -> xóa phòng chờ đang giữ.
5. Nếu đang `IN_GAME` -> gọi `match_on_disconnect(session)` (xử thua `DISCONNECT`).
6. Xóa danh tính phiên (`clear_session_identity`) -> nếu sau đó `lobby_on_disconnect()` gọi lại sau `LOGOUT`, `was_logged_in` sẽ là `false`, không bị broadcast trùng!
7. Nếu trước đó đã đăng nhập -> broadcast `STATUS_CHANGE` (`OFFLINE`).

#### 12. `find_challenger(const ClientSession *target, const char *challenger_name)` *(dòng 667–679)*
Tìm `ClientSession *` đang ở `IDLE` có tên `challenger_name` và đang giữ lời thách đấu gửi tới `target->username`. Dùng cho `ACCEPT` và `DECLINE`.

#### 13. `matchmaking_window(int64_t wait_sec)` *(dòng 956–960)*
Tính biên độ chênh lệch ELO cho phép theo thời gian chờ tìm trận:
* `wait_sec >= 25` → `9999` (ghép bất kỳ).
* Ngược lại → `100 + (wait_sec / 5) * 100` (tức `0–4s: ±100`, `5–9s: ±200`, ..., `20–24s: ±500`).

---

### 3B. Public API & Callbacks của `lobby.h`

#### 14. `lobby_init(DBContext *db)` *(dòng 173–181)*
Lưu con trỏ `g_db`, xóa trắng `g_sessions[]` và `g_rooms[]`, đặt `g_next_room_id = 1`, đặt `current_match_index = -1` cho toàn bộ slot.

#### 15. `lobby_on_connect(ClientConn *conn, int64_t now)` *(dòng 183–195)*
Được `network.c` gọi ngay khi `accept()` client mới: khởi tạo `g_sessions[idx]` với `active = true`, `state = CLIENT_STATE_CONNECTED`, `current_match_index = -1`, và gắn `conn->user_data = session`.

#### 16. `lobby_find_session_by_username(const char *username)` *(dòng 197–207)*
Tìm phiên đang online (đã đăng nhập, tức `state != CLIENT_STATE_CONNECTED`) theo đúng `username`.

#### 17. `lobby_broadcast_status_change(const char *username, PlayerStatus status)` *(dòng 209–231)*
Gửi sự kiện `{"type":"STATUS_CHANGE","user":"<username>","status":"<status>"}` tới tất cả người chơi đang ở **`IDLE` hoặc `IN_ROOM`** (không gửi `OFFLINE` cho chính người vừa thoát).

#### 18. `lobby_on_match_started(ClientSession *red, ClientSession *yellow, int match_index, int room_id)` *(dòng 233–260)*
**Điểm chuyển trạng thái duy nhất Sảnh → Trận** (được `match.c` gọi sau khi `db_match_create` thành công):
* Nếu có `room_id > 0` -> đổi phòng sang `ROOM_STATUS_PLAYING`.
* Với mỗi người chơi human (`!= NULL`, hỗ trợ cả ván Bot khi 1 bên là `NULL`): hủy challenge liên quan, tắt `is_searching_match`, xóa `rematch`, đổi `state = CLIENT_STATE_IN_GAME`, gán `current_match_index` và `current_room_id`, broadcast `STATUS_CHANGE (IN_GAME)`.

#### 19. `lobby_on_match_ended(ClientSession *red, const char *red_name, ClientSession *yellow, const char *yellow_name, int room_id, int turn_time_sec)` *(dòng 262–298)*
**Điểm chuyển trạng thái duy nhất Trận → Sảnh** (được `match.c` gọi khi ván kết thúc):
* Nếu có `room_id > 0` -> xóa phòng.
* Với mỗi người chơi human còn kết nối: trả `state = CLIENT_STATE_IDLE`, `current_match_index = -1`, `current_room_id = 0`, điền đầy đủ thông tin `rematch` (`last_opponent`, `last_color`, `last_turn_time_sec`, `rematch_available = true`, `rematch_offered = false`), và broadcast `STATUS_CHANGE (IDLE)`.

#### 20. `lobby_on_disconnect(ClientConn *conn)` *(dòng 332–341)*
Được `network_reap_closing()` / `network_shutdown()` gọi khi đóng socket: chạy `perform_session_cleanup(session)` rồi hủy liên kết `session->active = false`, `session->conn = NULL`, `conn->user_data = NULL`.

#### 21. `lobby_on_line(ClientConn *conn, const char *line, int64_t now)` *(dòng 851–954)*
**Bộ phân tích cú pháp, Pre-dispatch Guard và bộ định tuyến lệnh trung tâm** (Edge Cases `#04`, `#05`, `#18`):
1. Cập nhật `conn->last_active_time = now`.
2. `cJSON_Parse(line)`: nếu lỗi hoặc không phải JSON Object -> `ERR 107` (`id: null`).
3. Kiểm tra `"id"`: phải là số nguyên chính xác (`extract_exact_int64`); thiếu/sai kiểu -> `ERR 107` (`id: null`); `<= 0` -> `ERR 101` (echo `id`).
4. Kiểm tra `"type"`: phải là chuỗi không rỗng; thiếu/sai kiểu -> `ERR 107` (echo `id`).
5. `!protocol_is_known_command(cmd)` -> `ERR 100 unknown_command`.
6. `!protocol_is_cmd_allowed_in_state(cmd, s->state)` -> `ERR 400 invalid_state`.
7. Nếu đang `IDLE` và `protocol_is_cmd_blocked_while_searching(cmd, is_searching_match)` -> `ERR 400 invalid_state` (`#18`).
8. Định tuyến tới 1 trong 18 `handle_*` nội bộ, hoặc chuyển tiếp `REMATCH`/`REMATCH_DECLINE` sang `match_handle_rematch*`, hoặc chuyển tiếp các lệnh trong trận (`MOVE`, `SYNC`, `RESIGN`, `DRAW_*`, `PAUSE_*`, `RESUME`) sang `match_handle_command()`.
9. Cuối hàm luôn gọi `cJSON_Delete(root)` (0 leak).

#### 22. `lobby_tick(int64_t now)` *(dòng 962–1036)*
Chạy định kỳ trong vòng lặp chính, thực hiện 3 tác vụ nền:
1. **Timeout 45s (`#09`):** Duyệt mọi `ClientConn` đang mở (kể cả chưa đăng nhập `CONNECTED`); nếu `now - last_active_time >= 45` -> đặt `c->closing = true`.
2. **Hết hạn Challenge 30s (`#15`):** Duyệt mọi session `IDLE` đang giữ outgoing challenge; nếu quá `30s` -> xóa cờ và gửi `CHALLENGE_EXPIRED` cho cả 2 phía.
3. **Ghép cặp ELO (`FIND_MATCH`):** Vòng lặp tham lam tìm cặp `(best_a, best_b)` đang tìm trận có chênh lệch `|elo_a - elo_b|` nhỏ nhất và `<= max(window_a, window_b)`, rồi gọi `match_create_pvp(..., responder=NULL, ...)` (nếu DB/slot lỗi thì dừng tick để thử lại sau).

---

### 3C. Các Command Handler (`static void handle_*`)

| # | Hàm | Dòng | Chức năng & Validate chính |
|---|---|---|---|
| 1 | `handle_register` | 343–365 | Validate `user`/`pass` kiểu string (`101`), format (`105`), chặn tiền tố `BOT_` (`103`), gọi `db_create_user()` -> trả `OK`. |
| 2 | `handle_login` | 367–408 | Validate `user`/`pass` (`101`, `105`). **Gọi `db_verify_login()` kiểm tra mật khẩu trước (`102`)**, rồi mới kiểm tra trùng phiên online (`lobby_find_session_by_username` -> `104`). Thành công -> chuyển `IDLE`, trả `OK` kèm `elo`, broadcast `STATUS_CHANGE (IDLE)`. |
| 3 | `handle_logout` | 410–414 | Gọi `perform_session_cleanup(s)`, gửi `OK LOGOUT`, rồi gọi `network_request_close(s->conn)` để flush xong mới đóng socket (`#10`). |
| 4 | `handle_changepass` | 416–434 | Validate `old`/`new` string (`101`) và format mật khẩu (`105`), gọi `db_change_password()` (`106` nếu sai pass cũ) -> trả `OK`. |
| 5 | `handle_profile` | 436–469 | Lấy `user` tùy chọn (mặc định chính mình), gọi `db_get_profile()`, trả `OK` kèm đầy đủ thống kê PvP (`wins/losses/draws`) và vs Bot (`bot_wins/bot_losses/bot_draws`). |
| 6 | `handle_list_players` | 471–498 | Gom tối đa `40` người chơi online theo thứ tự ưu tiên `IDLE` → `IN_ROOM` → `IN_GAME`, trả mảng `players` (`user`, `elo`, `status`). |
| 7 | `handle_create_room` | 500–539 | Validate `turn_time` (`101`), tìm slot phòng trống (`500` nếu hết `64` phòng), hủy challenge & rematch pending, tạo phòng `WAITING`, chuyển host sang `IN_ROOM`, trả `OK` (`room_id`, `turn_time`), broadcast `STATUS_CHANGE (IN_ROOM)`. |
| 8 | `handle_join_room` | 541–567 | Validate `room_id > 0` (`101`), tìm phòng (`401`), kiểm tra `WAITING` (`402`), tìm host đang `IN_ROOM` (`401`), gọi thẳng `match_create_pvp()` (DB-first). |
| 9 | `handle_leave_room` | 569–578 | Xóa phòng `current_room_id`, đưa host về `IDLE`, trả `OK`, broadcast `STATUS_CHANGE (IDLE)`. |
| 10 | `handle_list_rooms` | 580–604 | Trả tối đa `40` phòng đang hoạt động (`room_id`, `host`, `players` 1 hoặc 2, `status`, `turn_time`). |
| 11 | `handle_challenge` | 606–665 | Validate `user` & `turn_time` (`101`), chặn tự thách đấu (`304`), chặn khi đã có outgoing challenge (`400`), tìm target (`301`). Nếu thách đấu chéo (`protocol_is_cross_challenge`, `#16`) -> hủy challenge của target + gửi `CHALLENGE_EXPIRED` cho target + trả `ERR 400`. Chặn target không `IDLE` hoặc đang `FIND_MATCH` (`302`). Lưu challenge, trả `OK`, gửi `CHALLENGED` cho target. |
| 12 | `handle_accept` | 681–697 | Validate `user` (`101`), tìm lời mời hợp lệ qua `find_challenger()` (`303`), gọi thẳng `match_create_pvp()` (DB-first). |
| 13 | `handle_decline` | 699–726 | Validate `user` (`101`), tìm lời mời qua `find_challenger()` (`303`), xóa cờ challenge của challenger, trả `OK`, gửi `CHALLENGE_DECLINED` cho challenger. |
| 14 | `handle_find_match` | 728–736 | Hủy challenge & rematch pending, bật `is_searching_match = true`, ghi `search_start_time = now`, trả `OK`. |
| 15 | `handle_cancel_match` | 738–742 | Tắt `is_searching_match = false`, `search_start_time = 0`, trả `OK`. |
| 16 | `handle_play_bot` | 744–759 | Validate `difficulty` (`EASY`/`MEDIUM`/`HARD`) và `turn_time` (`101`), gọi thẳng `match_create_bot()` với `human_is_red = true`. |
| 17 | `handle_history` | 761–812 | Validate `limit` (`1..30`, mặc định `20`) và `mode` tùy chọn (`"PVP"` / `"BOT"`), gọi `db_get_history()`, đóng gói mảng `games` (`game_id`, `opponent`, `result`, `elo_delta`, `time`) và trả `OK`. |
| 18 | `handle_get_game` | 814–849 | Validate `game_id > 0` (`101`), gọi `db_get_game()`, trả `OK` kèm `game_id`, `red`, `yellow`, `winner`, và mảng `moves`. |

---

### 3D. Weak Fallback Stubs cho Phần B *(dòng 1038–1275)*

Mục đích: Cho phép phần A biên dịch, chạy server và chạy unit test độc lập khi `database.c` và `match.c` của Thành viên B chưa được link. Nhờ thuộc tính `__attribute__((weak))` (`LOBBY_WEAK_SYM`), **ngay khi Thành viên B thêm `database.c` và `match.c`, linker sẽ tự động ưu tiên bản thật của B mà không cần sửa `lobby.c`**.

* **4 helper in-memory (`static`):**
  * `stub_hash_password` *(1063–1093)*: Tạo salt 16 ký tự từ `/dev/urandom` dạng `$6$<salt>$` và băm SHA-512 bằng `crypt_r()`.
  * `stub_verify_password` *(1095–1108)*: Kiểm tra mật khẩu bằng `crypt_r()` và so sánh constant-time (chống timing attack).
  * `stub_seed_bots` *(1110–1127)*: Tạo sẵn 3 tài khoản `BOT_EASY` (800), `BOT_MEDIUM` (1200), `BOT_HARD` (1600) trong mảng `g_stub_users[]`.
  * `stub_find_user` *(1129–1137)*: Tìm user trong mảng RAM `g_stub_users[]`.
* **11 weak stub cho `database.h` *(1139–1227)*:**
  * `db_load_env`, `db_connect` (reset mảng RAM + seed 3 Bot), `db_ensure_connected`, `db_cleanup_incomplete_matches`, `db_close`.
  * `db_create_user`, `db_verify_login` (từ chối Bot + kiểm tra mật khẩu), `db_change_password`, `db_get_profile` (hoạt động đầy đủ trên RAM).
  * `db_get_history` (trả danh sách rỗng), `db_get_game` (trả `ERR_GAME_NOT_FOUND`).
* **8 weak stub cho `match.h` *(1229–1275)*:**
  * `match_init_all`, `match_invalidate_rematch_on_leave_idle`, `match_on_disconnect`, `match_tick_timers` (no-op).
  * `match_create_pvp`, `match_create_bot` (gửi `ERR_SERVER_ERROR` `500` nếu có responder, trả `false`).
  * `match_handle_command`, `match_handle_rematch` (trả `ERR_INVALID_STATE` `400`), `match_handle_rematch_decline` (trả `ERR_NO_PENDING_OFFER` `204`).

---

## 4. File `server_c/tests/test_protocol.c`

Unit test kiểm chứng các inline helper trong `server_c/include/protocol.h`:

1. `test_validators()` *(dòng 11–40)*: Kiểm tra `protocol_is_valid_username`, `protocol_is_valid_password`, `protocol_is_valid_turn_time` (`0`, `5..120`), `protocol_has_bot_prefix` (không phân biệt hoa/thường), `protocol_opposite_color`.
2. `test_command_and_state_matrix()` *(dòng 42–77)*: Kiểm tra `PROTOCOL_VERSION == "2.1"`, `protocol_is_known_command`, ma trận quyền lệnh theo 4 trạng thái (`protocol_is_cmd_allowed_in_state`), và khóa lệnh khi đang `FIND_MATCH` (`protocol_is_cmd_blocked_while_searching`).
3. `test_controls_and_rematch_struct()` *(dòng 79–108)*: Kiểm tra reset lời mời hòa/pause khi đi nước hợp lệ (`protocol_controls_on_valid_move`), đóng băng & cộng bù thời gian khi pause/resume (`protocol_controls_on_pause` / `protocol_controls_on_resume`), và cấu trúc `ProtocolRematchState`.
4. `main()` *(dòng 110–116)*: Chạy lần lượt 3 hàm test trên và in `PASS`.

---

## 5. File `server_c/tests/test_framing_and_lobby.c`

Integration test chạy trực tiếp trên TCP loopback (`127.0.0.1`) với cổng động (`network_init(0)`) để kiểm chứng **18 Edge Cases `#01`–`#18`** của `network.c` + `lobby.c`:

* **7 hàm tiện ích test (`static`):**
  1. `pump_server(int rounds)` *(dòng 28–36)*: Bơm vòng lặp server (`network_poll_once(10)` -> `lobby_tick` -> `match_tick_timers` -> `network_reap_closing`) trong `rounds` lượt.
  2. `connect_loopback(uint16_t port)` *(dòng 38–50)*: Mở socket client TCP kết nối tới `127.0.0.1:port` và bơm server để hoàn tất `accept()`.
  3. `send_raw(int fd, const char *s, size_t len)` *(dòng 52–59)*: Gửi đủ `len` byte thô lên socket.
  4. `recv_line_blocking(int fd, char *out, size_t cap)` *(dòng 61–82)*: Vừa bơm server vừa đọc từng byte đến `'\n'` (timeout sau 40 lượt nếu server không phản hồi).
  5. `send_str(int fd, const char *s)` *(dòng 84–86)*: Wrapper gọi `send_raw(fd, s, strlen(s))`.
  6. `recv_json(int fd)` *(dòng 88–94)*: Đọc 1 dòng và parse thành `cJSON *`.
  7. `recv_response_json(int fd)` *(dòng 96–107)*: Đọc cho tới khi gặp `OK` hoặc `ERR` (tự bỏ qua các push event bất đồng bộ như `STATUS_CHANGE` chen ngang).
* **`main()` *(dòng 109–344)*:** Thực thi toàn bộ chuỗi kịch bản kiểm thử:
  * `#01`: Tách 1 lệnh `PING` qua 2 lần `send()`.
  * `#02`: Gửi gộp 3 lệnh `PING` kèm `\r\n` trong 1 lần `send()`.
  * `#03`: Dòng đúng `4096` byte (`OK`) vs dòng `4097` byte (`ERR 108`, `id: null`) và kiểm tra kết nối tự hồi phục ở lệnh kế tiếp.
  * `#04`–`#05`: JSON hỏng (`107`), `id <= 0` (`101`), lệnh lạ (`100`), sai trạng thái (`400`).
  * `#06`–`#08`: Chặn đăng ký `bot_test` (`103`), chặn đăng nhập `BOT_HARD` (`102`), `LOGIN` lần 2 cùng socket (`400`), socket thứ 2 sai mật khẩu trả `102` (không lộ `104`), đúng mật khẩu trả `104`.
  * `#10`: `LOGOUT` nhận đủ `OK` rồi server đóng socket sạch (client đọc được EOF `0`), sau đó socket khác đăng nhập lại bình thường.
  * `#11`–`#18`: Validate `turn_time`, tự thách đấu (`304`), khóa lệnh khi `FIND_MATCH` (`400`), thách đấu người đang tìm trận (`302`), thách đấu chéo (`400`), vòng đời phòng `CREATE_ROOM` -> `LEAVE_ROOM` -> `JOIN_ROOM` phòng đã xóa (`401`).
