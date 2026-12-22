# Connect Four Online (Nhóm 10)

Ứng dụng game đối kháng theo lượt **Connect Four Online** (bàn cờ cố định 6 hàng × 7 cột) sử dụng giao thức tầng ứng dụng **NDJSON v2.1** trên nền **TCP**.

## Thành viên Nhóm 10
- **A - Trần Trung Hiếu (20235934):** Network, `poll()`, Session, Lobby (`server_c/src/`, `server_c/include/`: `main.c`, `network.[hc]`, `lobby.[hc]`)
- **B - Nguyễn Đức Hoàng (20235938):** Game Engine, Match Lifecycle, ELO, Bot AI, PostgreSQL Database (`server_c/src/`, `server_c/include/`: `game_engine.[hc]`, `match.[hc]`, `elo.[hc]`, `ai_bot.[hc]`, `database.[hc]`)
- **C - Phạm Song Hào (20235930):** Client GUI (CustomTkinter), Network Thread, Mock Server & Replay (`client_python/`)

---

## Tài liệu dự án (Chuẩn đồng bộ v2.1)
- [`PLAN.md`](PLAN.md): Kế hoạch tổng thể v2.1, kiến trúc hệ thống, hợp đồng 7 file `.h`, thiết kế DB, thuật toán ELO & Bot AI, và lộ trình M0–M7 ưu tiên MVP chấm điểm.
- [`docs/report2/REPORT_2_PLAN.md`](docs/report2/REPORT_2_PLAN.md): Kế hoạch chuẩn bị **Báo cáo Tiến độ Lần 2 (Full System Design)**, bộ sơ đồ I/O, State Machine, ERD, đủ 5 Sequence Diagrams, đặc tả Wireframe 4 màn hình UI và dàn ý 18 slides.
- [`protocol_ndjson.md`](protocol_ndjson.md): Đặc tả giao thức tầng ứng dụng NDJSON v2.1 (Bản chuẩn Tiếng Việt, kèm danh mục 32 trường hợp biên `#01`–`#32`).
- [`protocol_ndjson_en.md`](protocol_ndjson_en.md): Đặc tả giao thức tầng ứng dụng NDJSON v2.1 (Tiếng Anh).
- [`server_c/include/protocol.h`](server_c/include/protocol.h): Header C v2.1 định nghĩa hằng số, mã lỗi, enum, struct và các hàm kiểm tra giao thức dùng chung.
- [`docs/General Requirement.txt`](docs/General%20Requirement.txt): Yêu cầu đề bài gốc.

## Cấu trúc thư mục
- `server_c/`: Mã nguồn C Server (`src/`, `include/`, `tests/`, `demos/`, `Makefile`).
- `client_python/`: Ứng dụng Client GUI bằng CustomTkinter và `mock_server.py`.
- `database/`: Lược đồ PostgreSQL (`schema.sql`) và cấu hình mẫu (`db_config.env.example`).
- `tests_integration/`: Kiểm thử tích hợp Client/Server.
- `docs/`: Tài liệu đề bài, báo cáo (`reports/`), thiết kế & sơ đồ (`report2/`).
- `scripts/`: Các script hỗ trợ demo và tạo báo cáo.

---

## Hướng dẫn cài đặt và chạy (Linux & Windows)

> **Lưu ý nền tảng:**
> - **Client Python (`client_python/`):** Chạy trực tiếp trên cả **Linux** và **Windows**.
> - **Server C (`server_c/`):** Sử dụng POSIX socket (`poll()`, `clock_gettime`, `crypt_r`), nên trên **Windows** cần biên dịch và chạy trong **WSL2 (Ubuntu)**; Client GUI trên Windows kết nối thẳng tới `127.0.0.1:5000`.

### 1. Cài đặt thư viện phụ thuộc

#### Trên Linux (Ubuntu / Debian) hoặc Windows (bên trong WSL2 Ubuntu)
```bash
sudo apt update
sudo apt install -y build-essential pkg-config postgresql libpq-dev libcjson-dev python3 python3-pip python3-venv python3-tk
```

*(Nếu dùng Windows chưa cài WSL2, mở PowerShell với quyền Administrator và chạy `wsl --install -d Ubuntu`, sau đó mở terminal Ubuntu để chạy lệnh trên.)*

#### Trên Linux (Arch Linux)
```bash
sudo pacman -S --needed base-devel pkgconf postgresql postgresql-libs cjson python python-pip tk
```

#### Môi trường Python cho Client GUI

**Linux (bash/zsh):**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r client_python/requirements.txt
```

**Windows (PowerShell):**
*(Yêu cầu cài Python 3.10+ có sẵn `tcl/tk` và chọn "Add Python to PATH".)*
```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r client_python\requirements.txt
```
*(Nếu dùng Command Prompt `cmd`, kích hoạt môi trường bằng `.venv\Scripts\activate.bat`.)*

---

### 2. Khởi tạo cơ sở dữ liệu PostgreSQL (Linux / WSL2 Ubuntu)

```bash
# Bật dịch vụ PostgreSQL:
# - Ubuntu / WSL2:
sudo service postgresql start
# - Arch Linux (lần đầu cần initdb):
# sudo -iu postgres initdb -D /var/lib/postgres/data
# sudo systemctl enable --now postgresql

# Tạo database connect_four và nạp bảng + 3 tài khoản Bot (BOT_EASY, BOT_MEDIUM, BOT_HARD)
sudo -u postgres createdb connect_four
sudo -u postgres psql -d connect_four -f database/schema.sql

# Tạo file cấu hình kết nối DB từ file mẫu
cp database/db_config.env.example database/db_config.env
```

---

### 3. Biên dịch, kiểm tra và chạy Server C (Linux / WSL2 Ubuntu)

```bash
cd server_c
make check-protocol
make test
make
./connect4_server
```

*(Server mặc định lắng nghe cổng `5000`, có thể đổi bằng `./connect4_server <port>` hoặc biến môi trường `CONNECT4_PORT`.)*

Server C sử dụng PostgreSQL thật cho tài khoản, hồ sơ, lịch sử và replay.
Điền thông tin vào `database/db_config.env`; server đọc được file này khi chạy
từ thư mục gốc hoặc `server_c/`. Các biến `PG*` đã đặt trong môi trường được
ưu tiên hơn file cấu hình. Nếu DB không kết nối được, các lệnh cần DB trả
`ERR 500`, không chuyển sang lưu tạm trong RAM.

`server_c/src/match.c` xử lý tạo trận DB-first, MOVE/SYNC, đầu hàng, xin hòa,
pause/resume, timeout, mất kết nối và đấu lại đổi màu. Khi lỗi lưu kết quả,
server trả người chơi về IDLE, gửi GAME_OVER với elo_delta=0 và ghi log lỗi.
Bot hiện đi nước hợp lệ ưu tiên cột giữa khi chưa liên kết `ai_bot.c`;
thuật toán AI EASY/MEDIUM/HARD thuộc issue #11. Khi module đó được thêm vào,
match tự gọi `bot_choose_move` theo mức độ đã chọn.

Kiểm thử PostgreSQL (cần `python3`, quyền tạo schema và kết nối qua biến `PG*`):

```bash
cd server_c
PGHOST=/var/run/postgresql PGDATABASE=connect_four make test-database
```

Test tạo schema riêng `connect4_test_<pid>` và xóa schema đó khi thành công,
không sửa bảng ứng dụng. Nếu test thất bại, schema được giữ để kiểm tra.
Test bao gồm mật khẩu SHA-512, lỗi SQL/rollback, thống kê PvP/Bot,
history/replay, phục hồi kết nối và TCP với hai lần khởi động server.
`integration_match_wire.py` chạy server C thật để kiểm tra trận PvP/Bot,
controls, rematch, timeout, mất kết nối và tiêm lỗi SQL lúc tạo/kết thúc trận.
`test_match.c` dùng thời gian giả lập để kiểm tra auto-resume 60 giây và
bù giờ ngay lập tức, đồng thời kiểm tra hòa 42 nước và giới hạn 128 trận.
`make test` chạy các unit test độc lập với PostgreSQL; riêng test lobby dùng
fixture RAM trong `server_c/tests/support/`.

---

### 4. Chạy Client GUI (Python)

**Linux:**
```bash
source .venv/bin/activate
python3 client_python/main.py
```

**Windows (PowerShell / CMD):**
```powershell
.\.venv\Scripts\Activate.ps1
python client_python\main.py
```

**Chạy nhanh demo có sẵn:**
- **Windows:** Nhấp đúp `scripts\Demo-GUI.cmd` (chạy Mock Server + GUI) hoặc `scripts\Demo-Phase2-B.cmd` (chạy kiểm thử Phase 2 qua WSL2).
- **Linux:** Chạy `python3 scripts/demo_gui.py` hoặc `python3 scripts/demo_phase2_b.py`.

---

### 5. Test nhanh Server bằng `nc` (Linux / WSL2 Ubuntu)

```bash
nc localhost 5000
{"type":"REGISTER","id":1,"user":"hieu","pass":"123456"}
{"type":"LOGIN","id":2,"user":"hieu","pass":"123456"}
{"type":"PLAY_BOT","id":3,"difficulty":"MEDIUM","turn_time":30}
```
