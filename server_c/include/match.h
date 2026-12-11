/** Phase 2 module contract. Owner: B - Nguyen Duc Hoang. See PLAN.md section 3.2. */
#ifndef MATCH_H
#define MATCH_H

#include "protocol.h"
#include "database.h"
#include "lobby.h"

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

#endif
