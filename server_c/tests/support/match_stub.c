/* Framing/lobby fixture only; production links match.c. */
#include "match.h"
void match_init_all(DBContext *db) { (void)db; }

bool match_create_pvp(ClientSession *red, ClientSession *yellow,
                                     int turn_time_sec, int room_id,
                                     ClientSession *responder, int64_t cmd_id,
                                     const char *cmd_name, int64_t now) {
    (void)red; (void)yellow; (void)turn_time_sec; (void)room_id; (void)cmd_name; (void)now;
    if (responder && responder->conn) {
        network_send_err(responder->conn, cmd_id, true, ERR_SERVER_ERROR);
    }
    return false;
}

bool match_create_bot(ClientSession *human, BotDifficulty diff,
                                     int turn_time_sec, bool human_is_red,
                                     int64_t cmd_id, const char *cmd_name, int64_t now) {
    (void)diff; (void)turn_time_sec; (void)human_is_red; (void)cmd_name; (void)now;
    if (human && human->conn) {
        network_send_err(human->conn, cmd_id, true, ERR_SERVER_ERROR);
    }
    return false;
}

void match_handle_command(ClientSession *sender, const char *cmd, int64_t cmd_id,
                                         const cJSON *msg, int64_t now) {
    (void)cmd; (void)msg; (void)now;
    if (sender && sender->conn) {
        network_send_err(sender->conn, cmd_id, true, ERR_INVALID_STATE);
    }
}

void match_handle_rematch(ClientSession *sender, int64_t cmd_id, int64_t now) {
    (void)now;
    if (sender && sender->conn) {
        network_send_err(sender->conn, cmd_id, true, ERR_INVALID_STATE);
    }
}

void match_handle_rematch_decline(ClientSession *sender, int64_t cmd_id) {
    if (sender && sender->conn) {
        network_send_err(sender->conn, cmd_id, true, ERR_NO_PENDING_OFFER);
    }
}

void match_invalidate_rematch_on_leave_idle(ClientSession *leaver) { (void)leaver; }
void match_on_disconnect(ClientSession *leaver) { (void)leaver; }
void match_tick_timers(int64_t now) { (void)now; }
