# Issue #12 — Remaining Client M5 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Hoàn thiện đồng hồ khi pause/resume, giao diện tạm dừng 60s và tìm/hủy trận ELO của issue #12.

**Architecture:** Server quyết định trạng thái ván, ghép đối thủ và kết quả hết giờ. Client hiển thị theo sự kiện qua queue hiện có; mọi thay đổi widget chạy trên main thread. Đồng hồ dùng thời gian monotonic và trạng thái tìm trận được quản lý riêng với trạng thái phiên IDLE.

**Tech Stack:** Python, CustomTkinter, unittest, TCP NDJSON, server C và PostgreSQL để nghiệm thu tích hợp.

---

## Điểm xuất phát và phạm vi

- Nhánh được kiểm tra: `feat/botMode-PVP`, commit `3d4b47f` (`feat: add bot matches to Python client and mock server`); working tree sạch trước khi tạo tài liệu này.
- Đã có UI Bot ba mức, gửi PLAY_BOT, lịch sử Tất cả/PvP/vs Bot và đồng hồ lượt cơ bản.
- Còn thiếu: freeze/resume đồng hồ; toàn bộ UI Pause/Resume; UI FIND_MATCH/CANCEL_MATCH và khóa thao tác sảnh.
- Nguồn chuẩn: `protocol_ndjson.md` mục 4, 6.5, 6.7, 6.10, các trường hợp #17–#19, #22, #25; `PLAN.md` C-06/C-07 và M5.
- Giữ nguyên wire protocol. PAUSED/RESUMED không mang thời gian còn lại; SYNC chỉ mang board và turn. Vì vậy đồng hồ phía client là hiển thị ước lượng theo lúc nhận event, server vẫn quyết định TIMEOUT.
- Không triển khai thuật toán ghép ELO trong client. Theo PLAN C-03, dùng fixture sự kiện có kiểm soát cho kiểm thử client; không mở rộng mock server thành một server sản xuất thứ hai.
- Checkout chưa có `server_c/src/match.c` và `server_c/src/database.c`: cần bản server đầy đủ của A/B cho bước nghiệm thu cuối. Unit/UI tests vẫn có thể triển khai trước.

## Bản đồ file

| File | Vai trò |
|---|---|
| `client_python/turn_clock.py` (mới) | Đồng hồ độc lập Tk: reset, freeze, resume, số giây hiển thị; tiêm clock để test không sleep. |
| `client_python/gui_board.py` | Gắn đồng hồ, nút pause/resume, popup lời mời, overlay, khóa nước đi và cleanup. |
| `client_python/gui_lobby.py` | Nút tìm/hủy, banner, trạng thái request/search và guard các thao tác sảnh. |
| `client_python/main.py` | Rà soát routing GAME_START, disconnect, logout và cleanup khi đổi màn hình. |
| `client_python/protocol_const.py` | Tái sử dụng CMD/EVT có sẵn; chỉ bổ sung hằng 60s nếu chưa có hằng tương đương. |
| `tests_integration/test_issue12_timer.py` (mới) | Kiểm thử đồng hồ bằng thời gian giả. |
| `tests_integration/test_issue12_pause.py` (mới) | Kiểm thử UI pause bằng fake client, phản hồi và push event được điều khiển. |
| `tests_integration/test_issue12_matchmaking.py` (mới) | Kiểm thử tìm/hủy và tranh chấp với GAME_START. |
| `docs/reports/issue12-validation.md` (mới khi nghiệm thu) | Ghi lệnh test, kết quả server thật và ảnh GUI. |

Đặt test mới trong `tests_integration/` vì `client_python/tests/` hiện bị `.gitignore` loại trừ. Dùng unittest sẵn có, không cần thêm pytest.

## Đợt 1 — Đồng hồ có thể đóng băng và tiếp tục

**Files:** tạo `client_python/turn_clock.py`, `tests_integration/test_issue12_timer.py`; sửa phần timer trong `client_python/gui_board.py`.

- [ ] Viết test cho hợp đồng `TurnClock(now=callable)`: `reset(seconds)`, `freeze()`, `resume()`, `remaining_seconds()`. Ví dụ test phải có trước phần triển khai:

```python
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "client_python"))
from turn_clock import TurnClock

class TurnClockTests(unittest.TestCase):
    def test_resume_preserves_fractional_remaining_time(self):
        now = [100.0]
        clock = TurnClock(now=lambda: now[0])
        clock.reset(30)
        now[0] = 110.25
        clock.freeze()
        now[0] = 160.25
        self.assertEqual(clock.remaining_seconds(), 20)
        clock.resume()
        now[0] = 161.25
        self.assertEqual(clock.remaining_seconds(), 19)

    def test_unlimited_turn(self):
        now = [0.0]
        clock = TurnClock(now=lambda: now[0])
        clock.reset(0)
        now[0] = 1000.0
        clock.freeze()
        clock.resume()
        self.assertIsNone(clock.remaining_seconds())
```

- [ ] Chạy `python -m unittest discover -s tests_integration -p test_issue12_timer.py -v`; lần đầu dự kiến lỗi import vì module chưa tồn tại.
- [ ] Triển khai clock với deadline monotonic. Freeze lưu phần giây chính xác; resume tạo deadline mới từ phần còn lại; chỉ làm tròn lên khi hiển thị. Freeze/resume lặp lại không cộng thêm giờ. `reset(0)` trả None để biểu thị không giới hạn.
- [ ] Tách thao tác đặt lại lượt khỏi thao tác lên lịch refresh UI trong BoardFrame. Chỉ reset ở GAME_START, MOVE thành công và OPP_MOVE. RESUMED không gọi hàm cũ vốn đặt lại toàn bộ turn_time.
- [ ] Dùng `after()` cập nhật nhãn từ clock; callback trễ vẫn tính đúng theo monotonic. Hủy callback cũ trước khi tạo callback mới. Khi hết 0s, hiển thị 0 và chờ GAME_OVER của server.
- [ ] Thêm test thời gian vượt deadline không âm, callback trễ, nhiều chu kỳ pause, turn_time=5 và 120, reset khi sang lượt. Chạy lại test, yêu cầu tất cả PASS.
- [ ] Commit đề xuất: `refactor: preserve turn time across pause and resume`.

**Nghiệm thu:** lượt 30s đã dùng 10.25s, pause bất kỳ khoảng nào rồi resume thì còn 19.75s, không nhảy về 30s.

## Đợt 2 — Luồng Pause/Resume và overlay

**Files:** sửa `client_python/gui_board.py`, rà soát `client_python/main.py`; tạo `tests_integration/test_issue12_pause.py`.

- [ ] Dựng fixture app/fake client ghi nhận `send_command`, giữ callback OK/ERR để test chủ động gọi. Dùng mẫu dựng GUI trong `client_python/tests/test_week3_board.py`; không import phụ thuộc vào bộ test đang bị ignore. Clock được giả lập, không sleep 60s.
- [ ] Viết các ca nhận PAUSE_OFFERED, PAUSED, RESUMED trước khi sửa handler; xác nhận chúng thất bại do UI/trạng thái chưa được cập nhật.
- [ ] Thêm trạng thái `_is_paused`, `_pause_offered_by_me`, `_pause_request_in_flight`, tham chiếu popup/overlay và callback countdown; khởi tạo/reset khi start_match và cleanup.
- [ ] Thêm nút “Tạm dừng” gửi PAUSE_OFFER. Chặn gửi đúp trong thời gian chờ phản hồi; OK chỉ báo đã gửi lời mời. Chỉ PAUSED mới đóng băng ván. ERR bỏ trạng thái pending tương ứng và hiện lỗi bằng format_error_message.
- [ ] PAUSE_OFFERED mở popup “Đồng ý” / “Từ chối”; hai nút gửi PAUSE_ACCEPT / PAUSE_DECLINE. Đóng popup bằng X tương đương từ chối; khóa nút khi request đang chờ. ERR 403 đóng lời mời đã hết hiệu lực.
- [ ] PAUSED đóng popup, freeze clock, hiện overlay trên vùng bàn cờ: “Ván đấu đang tạm dừng”, countdown 60s, nút “Tiếp tục”. Nút này gửi RESUME và chờ RESUMED trước khi gỡ overlay.
- [ ] Countdown overlay dùng deadline monotonic riêng. Khi về 0, hiện “Đang chờ máy chủ tiếp tục…”; không tự mở khóa ván. Server tự resume sau tối đa 60s.
- [ ] RESUMED gỡ overlay, resume clock, cập nhật nút và cho phép đi quân đúng lượt. PAUSE_DECLINED bỏ trạng thái lời mời và hiện thông báo.
- [ ] Khi paused, chặn cả UI và hàm submit_move/request_draw_offer/request_pause_offer; khóa nút xin hòa. Giữ SYNC và RESIGN có thể dùng vì giao thức cho phép. Popup xin hòa còn mở phải bị vô hiệu hóa/đóng để không gửi lệnh không phù hợp.
- [ ] MOVE hợp lệ hoặc OPP_MOVE hủy lời mời pause chưa được trả lời, gồm popup đang mở. GAME_OVER, disconnect và cleanup hủy mọi after callback, popup và overlay; callback đến muộn không làm hiện lại UI của ván cũ. Dùng số thế hệ ván hoặc game_id đã chụp trong callback để kiểm tra.
- [ ] Test Bot: PAUSE_OFFER → OK → PAUSED trực tiếp, không đợi popup người chơi thứ hai. Test turn_time=0 vẫn pause/overlay bình thường.
- [ ] Test event lặp, RESUMED chen trước phản hồi RESUME, GAME_OVER khi paused, lỗi 400/403, MOVE hủy lời mời và rematch không còn trạng thái pause cũ.
- [ ] Chạy `python -m unittest discover -s tests_integration -p test_issue12_pause.py -v`; yêu cầu PASS trên môi trường có Tk/display.
- [ ] Commit đề xuất: `feat: add pause and resume controls to game board`.

**Nghiệm thu:** cả PvP và Bot hỗ trợ pause; bàn cờ bị khóa đúng lúc; overlay biến mất theo RESUMED hoặc kết thúc ván; thời gian lượt được bảo toàn.

## Đợt 3 — Tìm trận ELO và khóa thao tác sảnh

**Files:** sửa `client_python/gui_lobby.py`, rà soát `client_python/main.py`; tạo `tests_integration/test_issue12_matchmaking.py`.

- [ ] Dùng fixture fake client như đợt 2 để kiểm tra request/callback và event đến xen kẽ, không cần thuật toán ghép đối thủ trong mock server.
- [ ] Thêm trạng thái UI riêng: `idle`, `starting`, `searching`, `cancelling`. `_local_status` vẫn giữ IDLE trong lúc tìm đúng giao thức. Tăng số thế hệ tìm trận khi GAME_START/disconnect/logout/reset để callback cũ không khôi phục màn hình sảnh.
- [ ] Thêm nút “Tìm trận ELO”, banner “Đang tìm đối thủ…” và nút “Hủy tìm”. FIND_MATCH và CANCEL_MATCH không có payload ELO hoặc turn_time; server đọc ELO tài khoản.
- [ ] Chuyển `idle → starting` ngay khi gửi FIND_MATCH và khóa thao tác xung đột. OK chuyển searching; ERR hoặc lỗi gửi đưa về idle và hiển thị lý do. Khi thành công dọn các popup challenge/rematch cũ phù hợp với quy tắc #17.
- [ ] Gửi CANCEL_MATCH: chuyển cancelling, chặn bấm lặp; OK đưa về idle; ERR khi phiên tìm vẫn còn hiệu lực đưa về searching và cho thử hủy lại. Nếu GAME_START đã đến thì callback cũ không được đưa UI về lobby.
- [ ] Dùng một điều kiện chung để khóa tạo phòng, vào phòng, thách đấu, chấp nhận thách đấu, đấu Bot và tìm lần nữa ở mọi trạng thái khác idle. Áp dụng tại `_update_banners`, `_render_players`, `_render_rooms` và ngay trong các hàm gửi lệnh. Kiểm tra lại guard khi xác nhận dialog đã mở trước lúc tìm.
- [ ] Giữ các thao tác xem hồ sơ/làm mới dữ liệu dùng được khi phù hợp giao thức; tránh mở replay làm mất nút hủy tìm: khóa mở replay trong lúc tìm. Đăng xuất vẫn khả dụng và dùng cleanup có sẵn.
- [ ] GAME_START là kết quả ghép trận: xóa banner/trạng thái tìm rồi chuyển bàn cờ bằng luồng có sẵn. Không tạo event MATCH_FOUND vì wire protocol không định nghĩa event này.
- [ ] Kiểm tra refresh LIST_PLAYERS/STATUS_CHANGE vẫn báo IDLE không làm mất cờ đang tìm; các nút được tạo lại sau refresh vẫn phải bị khóa.
- [ ] Viết test theo bảng chuyển trạng thái sau và chạy `python -m unittest discover -s tests_integration -p test_issue12_matchmaking.py -v`.

| Chuỗi sự kiện | Kết quả bắt buộc |
|---|---|
| Click tìm hai lần trước OK | Chỉ một FIND_MATCH |
| FIND_MATCH → ERR | Về idle, nút mở lại, có thông báo lỗi |
| FIND_MATCH → OK → refresh người chơi/phòng | Vẫn searching và vẫn khóa thao tác xung đột |
| searching → CANCEL_MATCH → OK | Banner ẩn, trở về idle |
| searching → CANCEL_MATCH → ERR | Giữ searching nếu chưa vào ván, cho hủy lại |
| CANCEL_MATCH đang chờ → GAME_START → ERR muộn | Giữ bàn cờ, không mở lại sảnh |
| Đang tìm → logout/disconnect → OK muộn | Không phục hồi trạng thái tìm ở phiên mới |
| Dialog Bot/phòng đã mở → bắt đầu tìm → xác nhận dialog | Không gửi PLAY_BOT/CREATE_ROOM |

- [ ] Commit đề xuất: `feat: add ELO matchmaking controls and lobby guards`.

## Đợt 4 — Hồi quy và nghiệm thu issue

- [ ] Chạy toàn bộ test mới từ gốc repository:

```powershell
python -m unittest discover -s tests_integration -p 'test_issue12_*.py' -v
```

Kỳ vọng: toàn bộ PASS; nếu Tk không có display phải ghi rõ phần GUI chưa được kiểm chứng, không xem skip là nghiệm thu GUI.

- [ ] Chạy bộ client có sẵn trên máy phát triển nếu còn tồn tại:

```powershell
python -m unittest discover -s client_python/tests -p 'test_*.py' -v
```

Ghi nhận lỗi nền riêng với lỗi mới. Bộ test này hiện không được theo dõi do gitignore, nên kết quả không thay thế bộ test issue12 được commit.

- [ ] Dùng hai client với hai tài khoản trên server C + PostgreSQL đầy đủ để thử: tìm nhau → GAME_START; tìm rồi hủy; pause từ mỗi bên; từ chối; tự resume sau 60s; RESIGN hoặc mất kết nối khi paused; rematch.
- [ ] Kiểm tra thủ công Bot EASY/MEDIUM/HARD, lượt 0/5/30/120s, lịch sử PvP/vs Bot và replay sau thay đổi. Với 30s, pause sau khoảng 10s, resume vẫn còn khoảng 20s theo thời điểm nhận event.
- [ ] Chụp ảnh banner tìm trận, popup pause và overlay; ghi commit server/client, lệnh, kết quả và các bước còn bị chặn vào `docs/reports/issue12-validation.md`.
- [ ] Kiểm tra `git diff --check`. Review chỉ có các file của đợt đang làm và test liên quan, không có cấu hình DB/credentials hay output build.
- [ ] Commit đề xuất: `test: cover remaining M5 client flows`.
- [ ] Khi được giao cập nhật GitHub, đánh dấu checklist và chuẩn bị draft PR tới nhánh tích hợp đã thống nhất, gán review cho thành viên C. Chỉ đề nghị đóng issue sau khi kiểm thử tích hợp đạt và các thay đổi đã merge.

## Điều kiện hoàn tất

- FIND_MATCH/CANCEL_MATCH hoạt động qua UI; không gửi thao tác sảnh xung đột trong khi tìm.
- PAUSE_OFFER/ACCEPT/DECLINE/RESUME hoạt động; overlay 60s tuân theo sự kiện server.
- Đồng hồ giữ phần thời gian còn lại qua pause; turn_time=0 và cleanup đúng.
- Bot và tab lịch sử đã có không bị hồi quy.
- Có bằng chứng test client và tích hợp server thật; cập nhật trạng thái issue phản ánh đúng bằng chứng đó.
