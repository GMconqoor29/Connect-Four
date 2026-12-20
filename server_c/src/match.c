/** Match lifecycle, controls and monotonic timers (Owner: B). */
#include "match.h"
#include "ai_bot.h"
#include "elo.h"
#include "game_engine.h"
#include <math.h>
#include <stdio.h>

/* Issue #11 supplies the full AI. Until linked, use a legal center-first move. */
extern int bot_choose_move(const ProtocolBoardState *, PieceColor, BotDifficulty)
    __attribute__((weak));

typedef struct {
    bool active;
    int game_id, room_id;
    ClientSession *players[2];
    int ids[2], elos[2];
    char names[2][USERNAME_MAX_LEN + 1];
    BotDifficulty difficulty;
    ProtocolBoardState board;
    ProtocolMatchControls ctrl;
    int moves[42], move_count;
} Match;

static Match matches[MAX_ACTIVE_MATCHES];
static DBContext *database;

static PieceColor color_of(int side) { return side == 0 ? PIECE_RED : PIECE_YELLOW; }
static GameResult result_for(PieceColor winner, int side) {
    return winner == PIECE_NONE ? GAME_RESULT_DRAW :
           winner == color_of(side) ? GAME_RESULT_WIN : GAME_RESULT_LOSS;
}
static void event(ClientSession *p, const cJSON *obj) {
    if (p && p->active && p->conn) network_send_json(p->conn, obj);
}
static cJSON *new_event(const char *type) {
    cJSON *obj = cJSON_CreateObject();
    cJSON_AddStringToObject(obj, KEY_TYPE, type);
    return obj;
}
static void simple_event(ClientSession *p, const char *type) {
    cJSON *obj = new_event(type);
    event(p, obj);
    cJSON_Delete(obj);
}
static void broadcast(Match *m, const char *type) {
    cJSON *obj = new_event(type);
    event(m->players[0], obj); event(m->players[1], obj);
    cJSON_Delete(obj);
}
static void decline_event(ClientSession *p, const char *user) {
    cJSON *obj = new_event(EVT_REMATCH_DECLINED);
    cJSON_AddStringToObject(obj, KEY_USER, user);
    event(p, obj);
    cJSON_Delete(obj);
}
static void error(ClientSession *p, int64_t id, ProtocolErrorCode code) {
    if (p && p->conn) network_send_err(p->conn, id, true, code);
}
static void ok(ClientSession *p, int64_t id, const char *cmd) {
    if (p && p->conn) network_send_ok(p->conn, id, cmd, NULL);
}
static Match *find_match(ClientSession *p, int *side) {
    if (!p || !p->active || p->state != CLIENT_STATE_IN_GAME ||
        p->current_match_index < 0 || p->current_match_index >= MAX_ACTIVE_MATCHES) return NULL;
    Match *m = &matches[p->current_match_index];
    if (!m->active) return NULL;
    for (int i = 0; i < 2; ++i) if (m->players[i] == p) {
        if (side) *side = i;
        return m;
    }
    return NULL;
}

void match_init_all(DBContext *db) {
    memset(matches, 0, sizeof(matches));
    database = db;
}

static void finish(Match *m, PieceColor winner, GameOverReason reason) {
    int delta[2] = {0, 0};
    if (m->ctrl.is_bot_match) {
        int human = m->players[0] ? 0 : 1;
        delta[human] = elo_compute_bot(m->elos[human], m->elos[1 - human], result_for(winner, human));
    } else {
        elo_compute_pvp(m->elos[0], m->elos[1], winner, &delta[0], &delta[1]);
    }
    ProtocolErrorCode rc = db_match_finish(database, m->game_id, m->ids[0], m->ids[1],
        m->ctrl.is_bot_match, winner, reason, delta[0], delta[1], m->moves, m->move_count);
    if (rc != ERR_NONE) {
        fprintf(stderr, "[match] Failed to persist game %d; ending with zero ELO delta.\n", m->game_id);
        delta[0] = delta[1] = 0;
    }
    m->active = false;
    for (int i = 0; i < 2; ++i) if (m->players[i]) m->players[i]->elo += delta[i];
    lobby_on_match_ended(m->players[0], m->names[0], m->players[1], m->names[1],
                         m->room_id, m->ctrl.turn_time_sec);
    for (int i = 0; i < 2; ++i) {
        cJSON *obj = new_event(EVT_GAME_OVER);
        cJSON_AddNumberToObject(obj, KEY_GAME_ID, m->game_id);
        cJSON_AddStringToObject(obj, KEY_RESULT, protocol_result_to_str(result_for(winner, i)));
        cJSON_AddStringToObject(obj, KEY_REASON, protocol_game_over_reason_to_str(reason));
        cJSON_AddNumberToObject(obj, KEY_ELO_DELTA, delta[i]);
        cJSON_AddNumberToObject(obj, KEY_NEW_ELO, m->players[i] ? m->players[i]->elo : m->elos[i]);
        event(m->players[i], obj);
        cJSON_Delete(obj);
    }
}

static void play_move(Match *m, int side, int col, ClientSession *sender, int64_t id, int64_t now) {
    int row;
    PieceColor color = color_of(side);
    if (!engine_drop_piece(&m->board, col, color, &row)) return;
    m->moves[m->move_count++] = col;
    protocol_controls_on_valid_move(&m->ctrl, now);
    if (sender) {
        cJSON *extra = cJSON_CreateObject();
        cJSON_AddNumberToObject(extra, KEY_COL, col);
        cJSON_AddNumberToObject(extra, KEY_ROW, row);
        network_send_ok(sender->conn, id, CMD_MOVE, extra);
    }
    cJSON *obj = new_event(EVT_OPP_MOVE);
    cJSON_AddNumberToObject(obj, KEY_COL, col);
    cJSON_AddNumberToObject(obj, KEY_ROW, row);
    event(m->players[1 - side], obj);
    cJSON_Delete(obj);
    if (engine_check_win(&m->board, row, col, color)) finish(m, color, GAME_OVER_REASON_CONNECT4);
    else if (engine_is_board_full(&m->board)) finish(m, PIECE_NONE, GAME_OVER_REASON_BOARD_FULL);
}

static void bot_move(Match *m, int64_t now) {
    if (!m->active || !m->ctrl.is_bot_match || m->ctrl.is_paused) return;
    int side = m->board.current_turn == PIECE_RED ? 0 : 1;
    if (m->players[side]) return;
    int col = bot_choose_move ? bot_choose_move(&m->board, color_of(side), m->difficulty) : -1;
    if (!engine_can_drop(&m->board, col)) {
        const int order[] = {3,2,4,1,5,0,6};
        for (int i = 0; i < 7; ++i) if (engine_can_drop(&m->board, order[i])) { col = order[i]; break; }
    }
    play_move(m, side, col, NULL, 0, now);
}

static void advance_timer(Match *m, int64_t now) {
    if (m->ctrl.is_paused) {
        if (now - m->ctrl.pause_start_time < PROTOCOL_MAX_PAUSE_SEC) return;
        protocol_controls_on_resume(&m->ctrl, now);
        broadcast(m, EVT_RESUMED);
        bot_move(m, now);
    }
    if (m->active && m->ctrl.turn_time_sec > 0 && now - m->ctrl.turn_start_time >= m->ctrl.turn_time_sec)
        finish(m, protocol_opposite_color(m->board.current_turn), GAME_OVER_REASON_TIMEOUT);
}

void match_invalidate_rematch_on_leave_idle(ClientSession *p) {
    if (!p || p->state != CLIENT_STATE_IDLE) return;
    ClientSession *peer = lobby_find_session_by_username(p->rematch.last_opponent);
    if (peer && !strcmp(peer->rematch.last_opponent, p->username)) {
        if (p->rematch.rematch_offered || peer->rematch.rematch_offered)
            decline_event(peer, p->username);
        peer->rematch.rematch_available = false;
        peer->rematch.rematch_offered = false;
    }
    /* Retain opponent identity so a later REMATCH can distinguish offline (301). */
    p->rematch.rematch_available = false;
    p->rematch.rematch_offered = false;
}

static bool create(ClientSession *red, ClientSession *yellow, BotDifficulty diff,
    int turn_time, int room_id, ClientSession *responder, int64_t id, const char *cmd, int64_t now) {
    int slot = -1;
    for (int i = 0; i < MAX_ACTIVE_MATCHES; ++i) if (!matches[i].active) { slot = i; break; }
    bool bot = diff != BOT_DIFFICULTY_NONE;
    if (slot < 0 || !database) { error(responder, id, ERR_SERVER_ERROR); return false; }
    if (bot && !db_ensure_connected(database)) { error(responder, id, ERR_SERVER_ERROR); return false; }
    int bot_id = bot ? database->bot_user_ids[diff] : 0;
    int game_id;
    if (db_match_create(database, red ? red->user_id : bot_id, yellow ? yellow->user_id : bot_id,
                        turn_time, bot, &game_id) != ERR_NONE) {
        error(responder, id, ERR_SERVER_ERROR);
        return false;
    }
    Match *m = &matches[slot];
    memset(m, 0, sizeof(*m));
    m->active = true; m->game_id = game_id; m->room_id = room_id; m->difficulty = diff;
    m->players[0] = red; m->players[1] = yellow;
    engine_init_board(&m->board);
    m->ctrl.is_bot_match = bot;
    m->ctrl.turn_time_sec = turn_time;
    m->ctrl.turn_start_time = now;
    for (int i = 0; i < 2; ++i) {
        ClientSession *p = m->players[i];
        m->ids[i] = p ? p->user_id : bot_id;
        m->elos[i] = p ? p->elo : protocol_bot_difficulty_to_elo(diff);
        snprintf(m->names[i], sizeof(m->names[i]), "%s", p ? p->username : protocol_bot_difficulty_to_user(diff));
    }
    if (responder) {
        cJSON *extra = NULL;
        if (cmd && !strcmp(cmd, CMD_JOIN_ROOM)) {
            extra = cJSON_CreateObject();
            cJSON_AddNumberToObject(extra, KEY_ROOM_ID, room_id);
        }
        network_send_ok(responder->conn, id, cmd, extra);
        if (cmd && !strcmp(cmd, CMD_JOIN_ROOM)) {
            cJSON *obj = new_event(EVT_ROOM_JOINED);
            cJSON_AddStringToObject(obj, KEY_USER, yellow->username);
            event(red, obj); cJSON_Delete(obj);
        }
    }
    if (!cmd || strcmp(cmd, CMD_REMATCH)) {
        match_invalidate_rematch_on_leave_idle(red);
        match_invalidate_rematch_on_leave_idle(yellow);
    }
    lobby_on_match_started(red, yellow, slot, room_id);
    for (int i = 0; i < 2; ++i) {
        cJSON *obj = new_event(EVT_GAME_START);
        cJSON_AddNumberToObject(obj, KEY_GAME_ID, game_id);
        cJSON_AddStringToObject(obj, KEY_OPPONENT, m->names[1 - i]);
        cJSON_AddStringToObject(obj, KEY_COLOR, protocol_color_to_str(color_of(i)));
        cJSON_AddBoolToObject(obj, KEY_FIRST, i == 0);
        cJSON_AddNumberToObject(obj, KEY_TURN_TIME, turn_time);
        event(m->players[i], obj); cJSON_Delete(obj);
    }
    bot_move(m, now);
    return true;
}

bool match_create_pvp(ClientSession *red, ClientSession *yellow, int turn_time, int room_id,
    ClientSession *responder, int64_t id, const char *cmd, int64_t now) {
    if (!red || !yellow || red == yellow || !red->active || !yellow->active ||
        (red->state != CLIENT_STATE_IDLE && red->state != CLIENT_STATE_IN_ROOM) ||
        yellow->state != CLIENT_STATE_IDLE || !protocol_is_valid_turn_time(turn_time)) {
        error(responder, id, ERR_INVALID_STATE); return false;
    }
    return create(red, yellow, BOT_DIFFICULTY_NONE, turn_time, room_id, responder, id, cmd, now);
}

bool match_create_bot(ClientSession *human, BotDifficulty diff, int turn_time, bool human_is_red,
    int64_t id, const char *cmd, int64_t now) {
    if (!human || !human->active || human->state != CLIENT_STATE_IDLE ||
        diff < BOT_DIFFICULTY_EASY || diff > BOT_DIFFICULTY_HARD || !protocol_is_valid_turn_time(turn_time)) {
        error(human, id, ERR_INVALID_STATE); return false;
    }
    return create(human_is_red ? human : NULL, human_is_red ? NULL : human,
                  diff, turn_time, 0, human, id, cmd, now);
}

void match_handle_command(ClientSession *p, const char *cmd, int64_t id, const cJSON *msg, int64_t now) {
    int side;
    Match *m = find_match(p, &side);
    if (!m || !cmd) { error(p, id, ERR_INVALID_STATE); return; }
    /* poll() can deliver a command at the deadline before the next timer tick. */
    advance_timer(m, now);
    if (!m->active) { error(p, id, ERR_INVALID_STATE); return; }
    PieceColor own = color_of(side);
    ClientSession *peer = m->players[1 - side];
    if (protocol_is_cmd_blocked_while_paused(cmd, m->ctrl.is_paused)) {
        error(p, id, ERR_INVALID_STATE); return;
    }
    if (!strcmp(cmd, CMD_MOVE)) {
        if (m->board.current_turn != own) { error(p, id, ERR_NOT_YOUR_TURN); return; }
        const cJSON *col = cJSON_GetObjectItemCaseSensitive(msg, KEY_COL);
        if (!cJSON_IsNumber(col) || !isfinite(col->valuedouble) || floor(col->valuedouble) != col->valuedouble) {
            error(p, id, ERR_BAD_ARGUMENTS); return;
        }
        if (col->valuedouble < 0 || col->valuedouble >= BOARD_COLS) { error(p, id, ERR_INVALID_COLUMN); return; }
        if (!engine_can_drop(&m->board, col->valueint)) { error(p, id, ERR_COLUMN_FULL); return; }
        play_move(m, side, col->valueint, p, id, now);
        bot_move(m, now);
    } else if (!strcmp(cmd, CMD_SYNC)) {
        char rows[BOARD_ROWS][BOARD_COLS + 1];
        engine_board_to_strings(&m->board, rows);
        cJSON *extra = cJSON_CreateObject(), *board = cJSON_AddArrayToObject(extra, KEY_BOARD);
        for (int i = 0; i < BOARD_ROWS; ++i) cJSON_AddItemToArray(board, cJSON_CreateString(rows[i]));
        cJSON_AddStringToObject(extra, KEY_TURN, protocol_color_to_str(m->board.current_turn));
        network_send_ok(p->conn, id, cmd, extra);
    } else if (!strcmp(cmd, CMD_RESIGN)) {
        ok(p, id, cmd); finish(m, protocol_opposite_color(own), GAME_OVER_REASON_RESIGN);
    } else if (!strcmp(cmd, CMD_DRAW_OFFER) || !strcmp(cmd, CMD_PAUSE_OFFER)) {
        bool draw = !strcmp(cmd, CMD_DRAW_OFFER);
        PieceColor *offer = draw ? &m->ctrl.draw_offered_by : &m->ctrl.pause_offered_by;
        if (*offer != PIECE_NONE || (draw && m->ctrl.is_bot_match)) { error(p, id, ERR_INVALID_STATE); return; }
        *offer = own;
        ok(p, id, cmd);
        if (!draw && m->ctrl.is_bot_match) {
            protocol_controls_on_pause(&m->ctrl, own, now); broadcast(m, EVT_PAUSED);
        } else simple_event(peer, draw ? EVT_DRAW_OFFERED : EVT_PAUSE_OFFERED);
    } else if (!strcmp(cmd, CMD_DRAW_ACCEPT) || !strcmp(cmd, CMD_DRAW_DECLINE) ||
               !strcmp(cmd, CMD_PAUSE_ACCEPT) || !strcmp(cmd, CMD_PAUSE_DECLINE)) {
        bool draw = !strcmp(cmd, CMD_DRAW_ACCEPT) || !strcmp(cmd, CMD_DRAW_DECLINE);
        bool accept = !strcmp(cmd, CMD_DRAW_ACCEPT) || !strcmp(cmd, CMD_PAUSE_ACCEPT);
        PieceColor *offer = draw ? &m->ctrl.draw_offered_by : &m->ctrl.pause_offered_by;
        if (*offer == PIECE_NONE || *offer == own) { error(p, id, ERR_NO_PENDING_OFFER); return; }
        *offer = PIECE_NONE;
        ok(p, id, cmd);
        if (accept && draw) finish(m, PIECE_NONE, GAME_OVER_REASON_DRAW_AGREED);
        else if (accept) { protocol_controls_on_pause(&m->ctrl, color_of(1 - side), now); broadcast(m, EVT_PAUSED); }
        else simple_event(peer, draw ? EVT_DRAW_DECLINED : EVT_PAUSE_DECLINED);
    } else if (!strcmp(cmd, CMD_RESUME)) {
        if (!m->ctrl.is_paused) { error(p, id, ERR_INVALID_STATE); return; }
        ok(p, id, cmd);
        protocol_controls_on_resume(&m->ctrl, now); broadcast(m, EVT_RESUMED);
        bot_move(m, now);
    } else error(p, id, ERR_INVALID_STATE);
}

void match_handle_rematch(ClientSession *p, int64_t id, int64_t now) {
    if (!p || p->state != CLIENT_STATE_IDLE || p->lobby_state.is_searching_match || !p->rematch.last_opponent[0]) {
        error(p, id, ERR_INVALID_STATE); return;
    }
    BotDifficulty diff = BOT_DIFFICULTY_NONE;
    for (int i = BOT_DIFFICULTY_EASY; i <= BOT_DIFFICULTY_HARD; ++i)
        if (!strcmp(p->rematch.last_opponent, protocol_bot_difficulty_to_user((BotDifficulty)i))) diff = (BotDifficulty)i;
    if (diff != BOT_DIFFICULTY_NONE) {
        if (!p->rematch.rematch_available) { error(p, id, ERR_INVALID_STATE); return; }
        match_create_bot(p, diff, p->rematch.last_turn_time_sec, p->rematch.last_color == PIECE_YELLOW,
                          id, CMD_REMATCH, now);
        return;
    }
    ClientSession *peer = lobby_find_session_by_username(p->rematch.last_opponent);
    if (!peer) { error(p, id, ERR_PLAYER_NOT_FOUND); return; }
    if (!p->rematch.rematch_available || p->rematch.rematch_offered || peer->state != CLIENT_STATE_IDLE ||
        peer->lobby_state.is_searching_match || !peer->rematch.rematch_available ||
        strcmp(peer->rematch.last_opponent, p->username)) { error(p, id, ERR_INVALID_STATE); return; }
    if (peer->rematch.rematch_offered) {
        ClientSession *red = p->rematch.last_color == PIECE_YELLOW ? p : peer;
        ClientSession *yellow = red == p ? peer : p;
        match_create_pvp(red, yellow, p->rematch.last_turn_time_sec, 0, p, id, CMD_REMATCH, now);
    } else {
        p->rematch.rematch_offered = true;
        ok(p, id, CMD_REMATCH); simple_event(peer, EVT_REMATCH_OFFERED);
    }
}

void match_handle_rematch_decline(ClientSession *p, int64_t id) {
    if (!p || p->state != CLIENT_STATE_IDLE || p->lobby_state.is_searching_match) { error(p, id, ERR_INVALID_STATE); return; }
    ClientSession *peer = lobby_find_session_by_username(p->rematch.last_opponent);
    if (!p->rematch.rematch_available || !peer || !peer->rematch.rematch_offered ||
        strcmp(peer->rematch.last_opponent, p->username)) { error(p, id, ERR_NO_PENDING_OFFER); return; }
    p->rematch.rematch_available = peer->rematch.rematch_available = false;
    p->rematch.rematch_offered = peer->rematch.rematch_offered = false;
    ok(p, id, CMD_REMATCH_DECLINE); decline_event(peer, p->username);
}

void match_on_disconnect(ClientSession *p) {
    int side;
    Match *m = find_match(p, &side);
    if (!m) return;
    /* Keep the session through ELO/stat calculation; its socket is already closing. */
    finish(m, color_of(1 - side), GAME_OVER_REASON_DISCONNECT);
    match_invalidate_rematch_on_leave_idle(p);
}

void match_tick_timers(int64_t now) {
    for (int i = 0; i < MAX_ACTIVE_MATCHES; ++i) {
        Match *m = &matches[i];
        if (!m->active) continue;
        advance_timer(m, now);
    }
}
