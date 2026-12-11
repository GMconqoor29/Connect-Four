# Connect Four Online (Nhóm 11)

Ứng dụng game đối kháng theo lượt **Connect Four Online** (bàn cờ cố định 6 hàng × 7 cột) sử dụng giao thức tầng ứng dụng **NDJSON v2.1** trên nền **TCP**.

## Thành viên Nhóm 11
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

## Hướng dẫn cài đặt và chạy

### 1. Cài đặt thư viện phụ thuộc

**Ubuntu / Debian:**
```bash
sudo apt update
sudo apt install -y build-essential pkg-config postgresql libpq-dev libcjson-dev python3 python3-pip python3-venv python3-tk
```

**Arch Linux:**
```bash
sudo pacman -S --needed base-devel pkgconf postgresql postgresql-libs cjson python python-pip tk
```

**Thư viện Python cho Client GUI:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r client_python/requirements.txt
```

### 2. Khởi tạo cơ sở dữ liệu PostgreSQL
```bash
# (Riêng trên Arch Linux lần đầu cài PostgreSQL: khởi tạo cluster và bật dịch vụ)
# sudo -iu postgres initdb -D /var/lib/postgres/data
# sudo systemctl enable --now postgresql

# Tạo database connect_four và nạp bảng + tài khoản Bot (BOT_EASY, BOT_MEDIUM, BOT_HARD)
sudo -u postgres createdb connect_four
sudo -u postgres psql -d connect_four -f database/schema.sql

# Tạo file cấu hình kết nối DB từ file mẫu
cp database/db_config.env.example database/db_config.env
```

### 3. Biên dịch, kiểm tra và chạy Server C
```bash
cd server_c
make check-protocol
make test
make
./connect4_server
```

### 4. Chạy Client GUI (Python)
```bash
source .venv/bin/activate
python3 client_python/main.py
```

### 5. Test nhanh Server bằng `nc`
```bash
nc localhost 5000
{"type":"REGISTER","id":1,"user":"hieu","pass":"123456"}
{"type":"LOGIN","id":2,"user":"hieu","pass":"123456"}
{"type":"PLAY_BOT","id":3,"difficulty":"MEDIUM","turn_time":30}
```
