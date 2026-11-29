/**
 * @file lobby.c
 * @brief ClientSession state machine, NDJSON pre-dispatch guard, auth, rooms,
 *        challenges, ELO matchmaking, and presence routing (Owner: A).
 */

#include "lobby.h"

#if defined(__has_include) && __has_include("match.h")
#include "match.h"
#else
void match_init_all(DBContext *db);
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

#include <crypt.h>
#include <fcntl.h>
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef struct {
    bool active;
    int room_id;
    char host[USERNAME_MAX_LEN + 1];
    RoomStatus status;
    int turn_time_sec;
} LobbyRoom;

static DBContext *g_db = NULL;
static ClientSession g_sessions[MAX_CLIENTS];
static LobbyRoom g_rooms[MAX_ROOMS];
static int g_next_room_id = 1;

static int find_conn_slot(const ClientConn *conn) {
    if (!conn) return -1;
    for (int i = 0; i < MAX_CLIENTS; ++i) {
        if (network_get_conn(i) == conn) {
            return i;
        }
    }
    return -1;
}

static LobbyRoom *find_room_by_id(int room_id) {
    if (room_id <= 0) return NULL;
    for (int i = 0; i < MAX_ROOMS; ++i) {
        if (g_rooms[i].active && g_rooms[i].room_id == room_id) {
            return &g_rooms[i];
        }
    }
    return NULL;
}

static void delete_room_by_id(int room_id) {
    LobbyRoom *r = find_room_by_id(room_id);
    if (r) {
        memset(r, 0, sizeof(*r));
    }
}

static PlayerStatus client_state_to_player_status(ClientState st) {
    switch (st) {
        case CLIENT_STATE_IDLE:    return PLAYER_STATUS_IDLE;
        case CLIENT_STATE_IN_ROOM: return PLAYER_STATUS_IN_ROOM;
        case CLIENT_STATE_IN_GAME: return PLAYER_STATUS_IN_GAME;
        default:                   return PLAYER_STATUS_OFFLINE;
    }
}

static bool extract_exact_int64(const cJSON *item, int64_t *out_val) {
    if (!item || !cJSON_IsNumber(item)) return false;
    double d = item->valuedouble;
    if (!isfinite(d) || d < -9007199254740991.0 || d > 9007199254740991.0) {
        return false;
    }
    int64_t v = (int64_t)d;
    if ((double)v != d) return false;
    *out_val = v;
    return true;
}

static const char *extract_string_field(const cJSON *obj, const char *key) {
    const cJSON *item = cJSON_GetObjectItemCaseSensitive(obj, key);
    if (!item || !cJSON_IsString(item) || !item->valuestring) return NULL;
    return item->valuestring;
}

static bool extract_optional_turn_time(const cJSON *obj, int *out_turn_time) {
    const cJSON *item = cJSON_GetObjectItemCaseSensitive(obj, KEY_TURN_TIME);
    if (!item) {
        *out_turn_time = PROTOCOL_DEFAULT_TURN_TIME_SEC;
        return true;
    }
    int64_t v = 0;
    if (!extract_exact_int64(item, &v) || v < INT_MIN || v > INT_MAX) {
        return false;
    }
    if (!protocol_is_valid_turn_time((int)v)) {
        return false;
    }
    *out_turn_time = (int)v;
    return true;
}

static void send_challenge_expired_event(ClientSession *target, const char *other_user) {
    if (!target || !target->active || !target->conn || target->conn->closing || !other_user) {
        return;
    }
    cJSON *evt = cJSON_CreateObject();
    if (!evt) return;
    cJSON_AddStringToObject(evt, KEY_TYPE, EVT_CHALLENGE_EXPIRED);
    cJSON_AddStringToObject(evt, KEY_USER, other_user);
    network_send_json(target->conn, evt);
    cJSON_Delete(evt);
}

static void lobby_cancel_challenges_involving(ClientSession *session) {
    if (!session || !session->active || session->username[0] == '\0') return;

    /* 1. Cancel outgoing challenge sent by this session */
    if (session->lobby_state.has_outgoing_challenge) {
        ClientSession *target = lobby_find_session_by_username(session->lobby_state.outgoing_target);
        session->lobby_state.has_outgoing_challenge = false;
        session->lobby_state.outgoing_target[0] = '\0';
        session->lobby_state.outgoing_challenge_time = 0;
        session->lobby_state.outgoing_turn_time_sec = PROTOCOL_DEFAULT_TURN_TIME_SEC;
        if (target && target != session) {
            send_challenge_expired_event(target, session->username);
        }
    }

    /* 2. Cancel any incoming challenges sent to this session by others */
    for (int i = 0; i < MAX_CLIENTS; ++i) {
        ClientSession *other = &g_sessions[i];
        if (!other->active || other == session) continue;
        if (other->lobby_state.has_outgoing_challenge &&
            strcmp(other->lobby_state.outgoing_target, session->username) == 0) {
            other->lobby_state.has_outgoing_challenge = false;
            other->lobby_state.outgoing_target[0] = '\0';
            other->lobby_state.outgoing_challenge_time = 0;
            other->lobby_state.outgoing_turn_time_sec = PROTOCOL_DEFAULT_TURN_TIME_SEC;
            send_challenge_expired_event(other, session->username);
        }
    }
}

static void clear_session_identity(ClientSession *session) {
    if (!session) return;
    ClientConn *conn = session->conn;
    memset(session, 0, sizeof(*session));
    session->conn = conn;
    session->current_match_index = -1;
}

void lobby_init(DBContext *db) {
    g_db = db;
    memset(g_sessions, 0, sizeof(g_sessions));
    memset(g_rooms, 0, sizeof(g_rooms));
    g_next_room_id = 1;
    for (int i = 0; i < MAX_CLIENTS; ++i) {
        g_sessions[i].current_match_index = -1;
    }
}

void lobby_on_connect(ClientConn *conn, int64_t now) {
    (void)now;
    int idx = find_conn_slot(conn);
    if (idx < 0) return;

    ClientSession *session = &g_sessions[idx];
    memset(session, 0, sizeof(*session));
    session->conn = conn;
    session->active = true;
    session->state = CLIENT_STATE_CONNECTED;
    session->current_match_index = -1;
    conn->user_data = session;
}

ClientSession *lobby_find_session_by_username(const char *username) {
    if (!username || username[0] == '\0') return NULL;
    for (int i = 0; i < MAX_CLIENTS; ++i) {
        ClientSession *s = &g_sessions[i];
        if (s->active && s->state != CLIENT_STATE_CONNECTED &&
            strcmp(s->username, username) == 0) {
            return s;
        }
    }
    return NULL;
}

void lobby_broadcast_status_change(const char *username, PlayerStatus status) {
    if (!username || username[0] == '\0') return;

    cJSON *evt = cJSON_CreateObject();
    if (!evt) return;
    cJSON_AddStringToObject(evt, KEY_TYPE, EVT_STATUS_CHANGE);
    cJSON_AddStringToObject(evt, KEY_USER, username);
    cJSON_AddStringToObject(evt, KEY_STATUS, protocol_status_to_str(status));

    for (int i = 0; i < MAX_CLIENTS; ++i) {
        ClientSession *s = &g_sessions[i];
        if (!s->active || !s->conn || s->conn->closing || s->conn->close_after_flush) {
            continue;
        }
        if (s->state == CLIENT_STATE_IDLE || s->state == CLIENT_STATE_IN_ROOM) {
            if (status == PLAYER_STATUS_OFFLINE && strcmp(s->username, username) == 0) {
                continue;
            }
            network_send_json(s->conn, evt);
        }
    }
    cJSON_Delete(evt);
}

void lobby_on_match_started(ClientSession *red, ClientSession *yellow,
                            int match_index, int room_id) {
    ClientSession *players[2] = { red, yellow };

    if (room_id > 0) {
        LobbyRoom *r = find_room_by_id(room_id);
        if (r) {
            r->status = ROOM_STATUS_PLAYING;
        }
    }

    for (int i = 0; i < 2; ++i) {
        ClientSession *p = players[i];
        if (!p || !p->active) continue;

        lobby_cancel_challenges_involving(p);
        p->lobby_state.is_searching_match = false;
        p->lobby_state.search_start_time = 0;
        memset(&p->rematch, 0, sizeof(p->rematch));

        p->state = CLIENT_STATE_IN_GAME;
        p->current_match_index = match_index;
        if (room_id > 0) {
            p->current_room_id = room_id;
        }
        lobby_broadcast_status_change(p->username, PLAYER_STATUS_IN_GAME);
    }
}

void lobby_on_match_ended(ClientSession *red, const char *red_name,
                          ClientSession *yellow, const char *yellow_name,
                          int room_id, int turn_time_sec) {
    if (room_id > 0) {
        delete_room_by_id(room_id);
    }

    struct {
        ClientSession *self;
        const char *opp_name;
        PieceColor color;
    } sides[2] = {
        { red, yellow_name, PIECE_RED },
        { yellow, red_name, PIECE_YELLOW }
    };

    for (int i = 0; i < 2; ++i) {
        ClientSession *p = sides[i].self;
        if (!p || !p->active) continue;

        p->state = CLIENT_STATE_IDLE;
        p->current_match_index = -1;
        p->current_room_id = 0;

        memset(&p->rematch, 0, sizeof(p->rematch));
        if (sides[i].opp_name && sides[i].opp_name[0] != '\0') {
            snprintf(p->rematch.last_opponent, sizeof(p->rematch.last_opponent),
                     "%s", sides[i].opp_name);
            p->rematch.last_color = sides[i].color;
            p->rematch.last_turn_time_sec = turn_time_sec;
            p->rematch.rematch_available = true;
            p->rematch.rematch_offered = false;
        }

        lobby_broadcast_status_change(p->username, PLAYER_STATUS_IDLE);
    }
}

static void perform_session_cleanup(ClientSession *session) {
    if (!session || !session->active) return;

    bool was_logged_in = (session->state != CLIENT_STATE_CONNECTED &&
                          session->username[0] != '\0');
    char uname[USERNAME_MAX_LEN + 1];
    snprintf(uname, sizeof(uname), "%s", session->username);

    lobby_cancel_challenges_involving(session);
    session->lobby_state.is_searching_match = false;
    session->lobby_state.search_start_time = 0;

    if (was_logged_in) {
        match_invalidate_rematch_on_leave_idle(session);
    }

    if (session->state == CLIENT_STATE_IN_ROOM && session->current_room_id > 0) {
        delete_room_by_id(session->current_room_id);
        session->current_room_id = 0;
    }

    if (session->state == CLIENT_STATE_IN_GAME) {
        match_on_disconnect(session);
    }

    clear_session_identity(session);

    if (was_logged_in) {
        lobby_broadcast_status_change(uname, PLAYER_STATUS_OFFLINE);
    }
}

void lobby_on_disconnect(ClientConn *conn) {
    if (!conn || !conn->user_data) return;
    ClientSession *session = (ClientSession *)conn->user_data;
    if (!session->active) return;

    perform_session_cleanup(session);
    session->active = false;
    session->conn = NULL;
    conn->user_data = NULL;
}

static void handle_register(ClientSession *s, int64_t cmd_id, const cJSON *msg) {
    const char *user = extract_string_field(msg, KEY_USER);
    const char *pass = extract_string_field(msg, KEY_PASS);
    if (!user || !pass) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }
    if (!protocol_is_valid_username(user) || !protocol_is_valid_password(pass)) {
        network_send_err(s->conn, cmd_id, true, ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT);
        return;
    }
    if (protocol_has_bot_prefix(user)) {
        network_send_err(s->conn, cmd_id, true, ERR_USERNAME_TAKEN);
        return;
    }

    ProtocolErrorCode rc = db_create_user(g_db, user, pass);
    if (rc != ERR_NONE) {
        network_send_err(s->conn, cmd_id, true, rc);
        return;
    }
    network_send_ok(s->conn, cmd_id, CMD_REGISTER, NULL);
}

static void handle_login(ClientSession *s, int64_t cmd_id, const cJSON *msg) {
    const char *user = extract_string_field(msg, KEY_USER);
    const char *pass = extract_string_field(msg, KEY_PASS);
    if (!user || !pass) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }
    if (!protocol_is_valid_username(user) || !protocol_is_valid_password(pass)) {
        network_send_err(s->conn, cmd_id, true, ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT);
        return;
    }

    /* Security order: verify password in DB BEFORE checking duplicate login (ERR 104) */
    int uid = 0;
    int elo = DEFAULT_ELO;
    ProtocolErrorCode rc = db_verify_login(g_db, user, pass, &uid, &elo);
    if (rc != ERR_NONE) {
        network_send_err(s->conn, cmd_id, true, rc);
        return;
    }

    if (lobby_find_session_by_username(user) != NULL) {
        network_send_err(s->conn, cmd_id, true, ERR_ALREADY_LOGGED_IN);
        return;
    }

    s->user_id = uid;
    snprintf(s->username, sizeof(s->username), "%s", user);
    s->elo = elo;
    s->state = CLIENT_STATE_IDLE;
    s->current_room_id = 0;
    s->current_match_index = -1;
    memset(&s->lobby_state, 0, sizeof(s->lobby_state));
    memset(&s->rematch, 0, sizeof(s->rematch));

    cJSON *extra = cJSON_CreateObject();
    if (extra) {
        cJSON_AddNumberToObject(extra, KEY_ELO, (double)elo);
    }
    network_send_ok(s->conn, cmd_id, CMD_LOGIN, extra);
    lobby_broadcast_status_change(s->username, PLAYER_STATUS_IDLE);
}

static void handle_logout(ClientSession *s, int64_t cmd_id) {
    perform_session_cleanup(s);
    network_send_ok(s->conn, cmd_id, CMD_LOGOUT, NULL);
    network_request_close(s->conn);
}

static void handle_changepass(ClientSession *s, int64_t cmd_id, const cJSON *msg) {
    const char *old_p = extract_string_field(msg, KEY_OLD);
    const char *new_p = extract_string_field(msg, KEY_NEW);
    if (!old_p || !new_p) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }
    if (!protocol_is_valid_password(old_p) || !protocol_is_valid_password(new_p)) {
        network_send_err(s->conn, cmd_id, true, ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT);
        return;
    }

    ProtocolErrorCode rc = db_change_password(g_db, s->user_id, old_p, new_p);
    if (rc != ERR_NONE) {
        network_send_err(s->conn, cmd_id, true, rc);
        return;
    }
    network_send_ok(s->conn, cmd_id, CMD_CHANGEPASS, NULL);
}

static void handle_profile(ClientSession *s, int64_t cmd_id, const cJSON *msg) {
    const cJSON *user_item = cJSON_GetObjectItemCaseSensitive(msg, KEY_USER);
    const char *target_user = s->username;

    if (user_item != NULL) {
        if (!cJSON_IsString(user_item) || !user_item->valuestring ||
            user_item->valuestring[0] == '\0') {
            network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
            return;
        }
        target_user = user_item->valuestring;
    }

    ProtocolUserProfile prof;
    memset(&prof, 0, sizeof(prof));
    ProtocolErrorCode rc = db_get_profile(g_db, target_user, &prof);
    if (rc != ERR_NONE) {
        network_send_err(s->conn, cmd_id, true, rc);
        return;
    }

    cJSON *extra = cJSON_CreateObject();
    if (extra) {
        cJSON_AddStringToObject(extra, KEY_USER, prof.username);
        cJSON_AddNumberToObject(extra, KEY_ELO, (double)prof.elo);
        cJSON_AddNumberToObject(extra, KEY_WINS, (double)prof.wins);
        cJSON_AddNumberToObject(extra, KEY_LOSSES, (double)prof.losses);
        cJSON_AddNumberToObject(extra, KEY_DRAWS, (double)prof.draws);
        cJSON_AddNumberToObject(extra, KEY_BOT_WINS, (double)prof.bot_wins);
        cJSON_AddNumberToObject(extra, KEY_BOT_LOSSES, (double)prof.bot_losses);
        cJSON_AddNumberToObject(extra, KEY_BOT_DRAWS, (double)prof.bot_draws);
    }
    network_send_ok(s->conn, cmd_id, CMD_PROFILE, extra);
}

static void handle_list_players(ClientSession *s, int64_t cmd_id) {
    cJSON *extra = cJSON_CreateObject();
    cJSON *arr = extra ? cJSON_AddArrayToObject(extra, KEY_PLAYERS) : NULL;

    if (arr) {
        int count = 0;
        ClientState order[3] = {
            CLIENT_STATE_IDLE,
            CLIENT_STATE_IN_ROOM,
            CLIENT_STATE_IN_GAME
        };
        for (int pass = 0; pass < 3 && count < MAX_LIST_PLAYERS_LIMIT; ++pass) {
            for (int i = 0; i < MAX_CLIENTS && count < MAX_LIST_PLAYERS_LIMIT; ++i) {
                ClientSession *p = &g_sessions[i];
                if (!p->active || p->state != order[pass]) continue;
                cJSON *item = cJSON_CreateObject();
                if (!item) continue;
                cJSON_AddStringToObject(item, KEY_USER, p->username);
                cJSON_AddNumberToObject(item, KEY_ELO, (double)p->elo);
                cJSON_AddStringToObject(item, KEY_STATUS,
                                        protocol_status_to_str(client_state_to_player_status(p->state)));
                cJSON_AddItemToArray(arr, item);
                count++;
            }
        }
    }
    network_send_ok(s->conn, cmd_id, CMD_LIST_PLAYERS, extra);
}

static void handle_create_room(ClientSession *s, int64_t cmd_id, const cJSON *msg) {
    int turn_time = PROTOCOL_DEFAULT_TURN_TIME_SEC;
    if (!extract_optional_turn_time(msg, &turn_time)) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }

    int slot = -1;
    for (int i = 0; i < MAX_ROOMS; ++i) {
        if (!g_rooms[i].active) {
            slot = i;
            break;
        }
    }
    if (slot < 0) {
        network_send_err(s->conn, cmd_id, true, ERR_SERVER_ERROR);
        return;
    }

    lobby_cancel_challenges_involving(s);
    match_invalidate_rematch_on_leave_idle(s);

    LobbyRoom *r = &g_rooms[slot];
    r->active = true;
    r->room_id = g_next_room_id++;
    snprintf(r->host, sizeof(r->host), "%s", s->username);
    r->status = ROOM_STATUS_WAITING;
    r->turn_time_sec = turn_time;

    s->state = CLIENT_STATE_IN_ROOM;
    s->current_room_id = r->room_id;

    cJSON *extra = cJSON_CreateObject();
    if (extra) {
        cJSON_AddNumberToObject(extra, KEY_ROOM_ID, (double)r->room_id);
        cJSON_AddNumberToObject(extra, KEY_TURN_TIME, (double)r->turn_time_sec);
    }
    network_send_ok(s->conn, cmd_id, CMD_CREATE_ROOM, extra);
    lobby_broadcast_status_change(s->username, PLAYER_STATUS_IN_ROOM);
}

static void handle_join_room(ClientSession *s, int64_t cmd_id, const cJSON *msg, int64_t now) {
    const cJSON *rid_item = cJSON_GetObjectItemCaseSensitive(msg, KEY_ROOM_ID);
    int64_t rid64 = 0;
    if (!extract_exact_int64(rid_item, &rid64) || rid64 <= 0 || rid64 > INT_MAX) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }

    LobbyRoom *r = find_room_by_id((int)rid64);
    if (!r) {
        network_send_err(s->conn, cmd_id, true, ERR_ROOM_NOT_FOUND);
        return;
    }
    if (r->status != ROOM_STATUS_WAITING) {
        network_send_err(s->conn, cmd_id, true, ERR_ROOM_FULL);
        return;
    }

    ClientSession *host = lobby_find_session_by_username(r->host);
    if (!host || host->state != CLIENT_STATE_IN_ROOM || host == s) {
        network_send_err(s->conn, cmd_id, true, ERR_ROOM_NOT_FOUND);
        return;
    }

    /* DB-first: match_create_pvp sends OK + ROOM_JOINED + GAME_START on DB success, or ERR 500 on failure */
    match_create_pvp(host, s, r->turn_time_sec, r->room_id, s, cmd_id, CMD_JOIN_ROOM, now);
}

static void handle_leave_room(ClientSession *s, int64_t cmd_id) {
    if (s->current_room_id > 0) {
        delete_room_by_id(s->current_room_id);
    }
    s->state = CLIENT_STATE_IDLE;
    s->current_room_id = 0;

    network_send_ok(s->conn, cmd_id, CMD_LEAVE_ROOM, NULL);
    lobby_broadcast_status_change(s->username, PLAYER_STATUS_IDLE);
}

static void handle_list_rooms(ClientSession *s, int64_t cmd_id) {
    cJSON *extra = cJSON_CreateObject();
    cJSON *arr = extra ? cJSON_AddArrayToObject(extra, KEY_ROOMS) : NULL;

    if (arr) {
        int count = 0;
        for (int i = 0; i < MAX_ROOMS && count < MAX_LIST_ROOMS_LIMIT; ++i) {
            const LobbyRoom *r = &g_rooms[i];
            if (!r->active) continue;
            cJSON *item = cJSON_CreateObject();
            if (!item) continue;
            cJSON_AddNumberToObject(item, KEY_ROOM_ID, (double)r->room_id);
            cJSON_AddStringToObject(item, KEY_HOST, r->host);
            cJSON_AddNumberToObject(item, KEY_PLAYERS,
                                    (double)(r->status == ROOM_STATUS_WAITING ? 1 : 2));
            cJSON_AddStringToObject(item, KEY_STATUS,
                                    r->status == ROOM_STATUS_WAITING ? ROOM_STATUS_WAITING_STR
                                                                     : ROOM_STATUS_PLAYING_STR);
            cJSON_AddNumberToObject(item, KEY_TURN_TIME, (double)r->turn_time_sec);
            cJSON_AddItemToArray(arr, item);
            count++;
        }
    }
    network_send_ok(s->conn, cmd_id, CMD_LIST_ROOMS, extra);
}

static void handle_challenge(ClientSession *s, int64_t cmd_id, const cJSON *msg, int64_t now) {
    const char *target_name = extract_string_field(msg, KEY_USER);
    if (!target_name) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }

    int turn_time = PROTOCOL_DEFAULT_TURN_TIME_SEC;
    if (!extract_optional_turn_time(msg, &turn_time)) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }

    if (strcmp(target_name, s->username) == 0) {
        network_send_err(s->conn, cmd_id, true, ERR_CANNOT_CHALLENGE_SELF);
        return;
    }

    if (s->lobby_state.has_outgoing_challenge) {
        network_send_err(s->conn, cmd_id, true, ERR_INVALID_STATE);
        return;
    }

    ClientSession *target = lobby_find_session_by_username(target_name);
    if (!target) {
        network_send_err(s->conn, cmd_id, true, ERR_PLAYER_NOT_FOUND);
        return;
    }

    if (protocol_is_cross_challenge(&target->lobby_state, s->username)) {
        target->lobby_state.has_outgoing_challenge = false;
        target->lobby_state.outgoing_target[0] = '\0';
        target->lobby_state.outgoing_challenge_time = 0;
        target->lobby_state.outgoing_turn_time_sec = PROTOCOL_DEFAULT_TURN_TIME_SEC;
        send_challenge_expired_event(target, s->username);
        network_send_err(s->conn, cmd_id, true, ERR_INVALID_STATE);
        return;
    }

    if (target->state != CLIENT_STATE_IDLE || target->lobby_state.is_searching_match) {
        network_send_err(s->conn, cmd_id, true, ERR_PLAYER_BUSY);
        return;
    }

    s->lobby_state.has_outgoing_challenge = true;
    snprintf(s->lobby_state.outgoing_target, sizeof(s->lobby_state.outgoing_target),
             "%s", target->username);
    s->lobby_state.outgoing_turn_time_sec = turn_time;
    s->lobby_state.outgoing_challenge_time = now;

    network_send_ok(s->conn, cmd_id, CMD_CHALLENGE, NULL);

    cJSON *evt = cJSON_CreateObject();
    if (evt) {
        cJSON_AddStringToObject(evt, KEY_TYPE, EVT_CHALLENGED);
        cJSON_AddStringToObject(evt, KEY_FROM, s->username);
        network_send_json(target->conn, evt);
        cJSON_Delete(evt);
    }
}

static ClientSession *find_challenger(const ClientSession *target, const char *challenger_name) {
    if (!target || !challenger_name) return NULL;
    for (int i = 0; i < MAX_CLIENTS; ++i) {
        ClientSession *c = (ClientSession *)&g_sessions[i];
        if (!c->active || c->state != CLIENT_STATE_IDLE) continue;
        if (c->lobby_state.has_outgoing_challenge &&
            strcmp(c->username, challenger_name) == 0 &&
            strcmp(c->lobby_state.outgoing_target, target->username) == 0) {
            return c;
        }
    }
    return NULL;
}

static void handle_accept(ClientSession *s, int64_t cmd_id, const cJSON *msg, int64_t now) {
    const char *challenger_name = extract_string_field(msg, KEY_USER);
    if (!challenger_name) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }

    ClientSession *challenger = find_challenger(s, challenger_name);
    if (!challenger) {
        network_send_err(s->conn, cmd_id, true, ERR_NO_SUCH_CHALLENGE);
        return;
    }

    int turn_time = challenger->lobby_state.outgoing_turn_time_sec;
    /* DB-first: match_create_pvp inserts match row before sending OK / GAME_START or mutating state */
    match_create_pvp(challenger, s, turn_time, 0, s, cmd_id, CMD_ACCEPT, now);
}

static void handle_decline(ClientSession *s, int64_t cmd_id, const cJSON *msg) {
    const char *challenger_name = extract_string_field(msg, KEY_USER);
    if (!challenger_name) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }

    ClientSession *challenger = find_challenger(s, challenger_name);
    if (!challenger) {
        network_send_err(s->conn, cmd_id, true, ERR_NO_SUCH_CHALLENGE);
        return;
    }

    challenger->lobby_state.has_outgoing_challenge = false;
    challenger->lobby_state.outgoing_target[0] = '\0';
    challenger->lobby_state.outgoing_challenge_time = 0;
    challenger->lobby_state.outgoing_turn_time_sec = PROTOCOL_DEFAULT_TURN_TIME_SEC;

    network_send_ok(s->conn, cmd_id, CMD_DECLINE, NULL);

    cJSON *evt = cJSON_CreateObject();
    if (evt) {
        cJSON_AddStringToObject(evt, KEY_TYPE, EVT_CHALLENGE_DECLINED);
        cJSON_AddStringToObject(evt, KEY_USER, s->username);
        network_send_json(challenger->conn, evt);
        cJSON_Delete(evt);
    }
}

static void handle_find_match(ClientSession *s, int64_t cmd_id, int64_t now) {
    lobby_cancel_challenges_involving(s);
    match_invalidate_rematch_on_leave_idle(s);

    s->lobby_state.is_searching_match = true;
    s->lobby_state.search_start_time = now;

    network_send_ok(s->conn, cmd_id, CMD_FIND_MATCH, NULL);
}

static void handle_cancel_match(ClientSession *s, int64_t cmd_id) {
    s->lobby_state.is_searching_match = false;
    s->lobby_state.search_start_time = 0;
    network_send_ok(s->conn, cmd_id, CMD_CANCEL_MATCH, NULL);
}

static void handle_play_bot(ClientSession *s, int64_t cmd_id, const cJSON *msg, int64_t now) {
    const char *diff_str = extract_string_field(msg, KEY_DIFFICULTY);
    BotDifficulty diff = protocol_bot_difficulty_from_str(diff_str);
    if (diff == BOT_DIFFICULTY_NONE) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }

    int turn_time = PROTOCOL_DEFAULT_TURN_TIME_SEC;
    if (!extract_optional_turn_time(msg, &turn_time)) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }

    match_create_bot(s, diff, turn_time, true, cmd_id, CMD_PLAY_BOT, now);
}

static void handle_history(ClientSession *s, int64_t cmd_id, const cJSON *msg) {
    int limit = HISTORY_DEFAULT_LIMIT;
    const cJSON *lim_item = cJSON_GetObjectItemCaseSensitive(msg, KEY_LIMIT);
    if (lim_item != NULL) {
        int64_t lv = 0;
        if (!extract_exact_int64(lim_item, &lv) || lv < 1 || lv > HISTORY_MAX_LIMIT) {
            network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
            return;
        }
        limit = (int)lv;
    }

    const char *mode_filter = NULL;
    const cJSON *mode_item = cJSON_GetObjectItemCaseSensitive(msg, KEY_MODE);
    if (mode_item != NULL) {
        if (!cJSON_IsString(mode_item) || !mode_item->valuestring) {
            network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
            return;
        }
        if (strcmp(mode_item->valuestring, HISTORY_MODE_PVP_STR) == 0 ||
            strcmp(mode_item->valuestring, HISTORY_MODE_BOT_STR) == 0) {
            mode_filter = mode_item->valuestring;
        } else {
            network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
            return;
        }
    }

    ProtocolHistoryEntry entries[HISTORY_MAX_LIMIT];
    int count = 0;
    ProtocolErrorCode rc = db_get_history(g_db, s->user_id, mode_filter, limit, entries, &count);
    if (rc != ERR_NONE) {
        network_send_err(s->conn, cmd_id, true, rc);
        return;
    }

    cJSON *extra = cJSON_CreateObject();
    cJSON *arr = extra ? cJSON_AddArrayToObject(extra, KEY_GAMES) : NULL;
    if (arr) {
        for (int i = 0; i < count; ++i) {
            cJSON *g = cJSON_CreateObject();
            if (!g) continue;
            cJSON_AddNumberToObject(g, KEY_GAME_ID, (double)entries[i].game_id);
            cJSON_AddStringToObject(g, KEY_OPPONENT, entries[i].opponent);
            cJSON_AddStringToObject(g, KEY_RESULT, protocol_result_to_str(entries[i].result));
            cJSON_AddNumberToObject(g, KEY_ELO_DELTA, (double)entries[i].elo_delta);
            cJSON_AddNumberToObject(g, KEY_TIME, (double)entries[i].timestamp);
            cJSON_AddItemToArray(arr, g);
        }
    }
    network_send_ok(s->conn, cmd_id, CMD_HISTORY, extra);
}

static void handle_get_game(ClientSession *s, int64_t cmd_id, const cJSON *msg) {
    const cJSON *gid_item = cJSON_GetObjectItemCaseSensitive(msg, KEY_GAME_ID);
    int64_t gid64 = 0;
    if (!extract_exact_int64(gid_item, &gid64) || gid64 <= 0 || gid64 > INT_MAX) {
        network_send_err(s->conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }

    char red_name[USERNAME_MAX_LEN + 1];
    char yellow_name[USERNAME_MAX_LEN + 1];
    PieceColor winner = PIECE_NONE;
    int moves[TOTAL_CELLS];
    int move_count = 0;

    ProtocolErrorCode rc = db_get_game(g_db, (int)gid64, red_name, yellow_name,
                                       &winner, moves, &move_count);
    if (rc != ERR_NONE) {
        network_send_err(s->conn, cmd_id, true, rc);
        return;
    }

    cJSON *extra = cJSON_CreateObject();
    if (extra) {
        cJSON_AddNumberToObject(extra, KEY_GAME_ID, (double)gid64);
        cJSON_AddStringToObject(extra, KEY_RED, red_name);
        cJSON_AddStringToObject(extra, KEY_YELLOW, yellow_name);
        cJSON_AddStringToObject(extra, KEY_WINNER, protocol_winner_to_str(winner));
        cJSON *m_arr = cJSON_AddArrayToObject(extra, KEY_MOVES);
        if (m_arr) {
            for (int i = 0; i < move_count; ++i) {
                cJSON_AddItemToArray(m_arr, cJSON_CreateNumber((double)moves[i]));
            }
        }
    }
    network_send_ok(s->conn, cmd_id, CMD_GET_GAME, extra);
}

void lobby_on_line(ClientConn *conn, const char *line, int64_t now) {
    if (!conn || !conn->active || !line) return;
    ClientSession *s = (ClientSession *)conn->user_data;
    if (!s || !s->active) return;

    conn->last_active_time = now;

    cJSON *root = cJSON_Parse(line);
    if (!root || !cJSON_IsObject(root)) {
        cJSON_Delete(root);
        network_send_err(conn, 0, false, ERR_MALFORMED_JSON);
        return;
    }

    const cJSON *id_item = cJSON_GetObjectItemCaseSensitive(root, KEY_ID);
    int64_t cmd_id = 0;
    if (!extract_exact_int64(id_item, &cmd_id)) {
        cJSON_Delete(root);
        network_send_err(conn, 0, false, ERR_MALFORMED_JSON);
        return;
    }
    if (cmd_id <= 0) {
        cJSON_Delete(root);
        network_send_err(conn, cmd_id, true, ERR_BAD_ARGUMENTS);
        return;
    }

    const cJSON *type_item = cJSON_GetObjectItemCaseSensitive(root, KEY_TYPE);
    if (!type_item || !cJSON_IsString(type_item) || !type_item->valuestring ||
        type_item->valuestring[0] == '\0') {
        cJSON_Delete(root);
        network_send_err(conn, cmd_id, true, ERR_MALFORMED_JSON);
        return;
    }

    const char *cmd = type_item->valuestring;
    if (!protocol_is_known_command(cmd)) {
        cJSON_Delete(root);
        network_send_err(conn, cmd_id, true, ERR_UNKNOWN_COMMAND);
        return;
    }

    if (!protocol_is_cmd_allowed_in_state(cmd, s->state)) {
        cJSON_Delete(root);
        network_send_err(conn, cmd_id, true, ERR_INVALID_STATE);
        return;
    }

    if (s->state == CLIENT_STATE_IDLE &&
        protocol_is_cmd_blocked_while_searching(cmd, s->lobby_state.is_searching_match)) {
        cJSON_Delete(root);
        network_send_err(conn, cmd_id, true, ERR_INVALID_STATE);
        return;
    }

    if (strcmp(cmd, CMD_PING) == 0) {
        network_send_ok(conn, cmd_id, CMD_PING, NULL);
    } else if (strcmp(cmd, CMD_REGISTER) == 0) {
        handle_register(s, cmd_id, root);
    } else if (strcmp(cmd, CMD_LOGIN) == 0) {
        handle_login(s, cmd_id, root);
    } else if (strcmp(cmd, CMD_LOGOUT) == 0) {
        handle_logout(s, cmd_id);
    } else if (strcmp(cmd, CMD_CHANGEPASS) == 0) {
        handle_changepass(s, cmd_id, root);
    } else if (strcmp(cmd, CMD_PROFILE) == 0) {
        handle_profile(s, cmd_id, root);
    } else if (strcmp(cmd, CMD_LIST_PLAYERS) == 0) {
        handle_list_players(s, cmd_id);
    } else if (strcmp(cmd, CMD_CREATE_ROOM) == 0) {
        handle_create_room(s, cmd_id, root);
    } else if (strcmp(cmd, CMD_JOIN_ROOM) == 0) {
        handle_join_room(s, cmd_id, root, now);
    } else if (strcmp(cmd, CMD_LEAVE_ROOM) == 0) {
        handle_leave_room(s, cmd_id);
    } else if (strcmp(cmd, CMD_LIST_ROOMS) == 0) {
        handle_list_rooms(s, cmd_id);
    } else if (strcmp(cmd, CMD_CHALLENGE) == 0) {
        handle_challenge(s, cmd_id, root, now);
    } else if (strcmp(cmd, CMD_ACCEPT) == 0) {
        handle_accept(s, cmd_id, root, now);
    } else if (strcmp(cmd, CMD_DECLINE) == 0) {
        handle_decline(s, cmd_id, root);
    } else if (strcmp(cmd, CMD_FIND_MATCH) == 0) {
        handle_find_match(s, cmd_id, now);
    } else if (strcmp(cmd, CMD_CANCEL_MATCH) == 0) {
        handle_cancel_match(s, cmd_id);
    } else if (strcmp(cmd, CMD_PLAY_BOT) == 0) {
        handle_play_bot(s, cmd_id, root, now);
    } else if (strcmp(cmd, CMD_HISTORY) == 0) {
        handle_history(s, cmd_id, root);
    } else if (strcmp(cmd, CMD_GET_GAME) == 0) {
        handle_get_game(s, cmd_id, root);
    } else if (strcmp(cmd, CMD_REMATCH) == 0) {
        match_handle_rematch(s, cmd_id, now);
    } else if (strcmp(cmd, CMD_REMATCH_DECLINE) == 0) {
        match_handle_rematch_decline(s, cmd_id);
    } else {
        /* IN_GAME commands: MOVE, SYNC, RESIGN, DRAW_*, PAUSE_*, RESUME */
        match_handle_command(s, cmd, cmd_id, root, now);
    }

    cJSON_Delete(root);
}

static int matchmaking_window(int64_t wait_sec) {
    if (wait_sec >= 25) return 9999;
    if (wait_sec < 0) wait_sec = 0;
    return 100 + (int)(wait_sec / 5) * 100;
}

void lobby_tick(int64_t now) {
    /* 1. 45s keep-alive timeout (across ALL connection states) */
    for (int i = 0; i < MAX_CLIENTS; ++i) {
        ClientConn *c = network_get_conn(i);
        if (c && c->active && !c->closing) {
            if (now - c->last_active_time >= PROTOCOL_TIMEOUT_SEC) {
                c->closing = true;
            }
        }
    }

    /* 2. 30s challenge expiration */
    for (int i = 0; i < MAX_CLIENTS; ++i) {
        ClientSession *s = &g_sessions[i];
        if (!s->active || s->state != CLIENT_STATE_IDLE ||
            !s->lobby_state.has_outgoing_challenge) {
            continue;
        }
        if (now - s->lobby_state.outgoing_challenge_time >= PROTOCOL_CHALLENGE_TIMEOUT_SEC) {
            ClientSession *target = lobby_find_session_by_username(s->lobby_state.outgoing_target);
            char target_copy[USERNAME_MAX_LEN + 1];
            snprintf(target_copy, sizeof(target_copy), "%s", s->lobby_state.outgoing_target);

            s->lobby_state.has_outgoing_challenge = false;
            s->lobby_state.outgoing_target[0] = '\0';
            s->lobby_state.outgoing_challenge_time = 0;
            s->lobby_state.outgoing_turn_time_sec = PROTOCOL_DEFAULT_TURN_TIME_SEC;

            send_challenge_expired_event(s, target_copy);
            if (target && target != s) {
                send_challenge_expired_event(target, s->username);
            }
        }
    }

    /* 3. ELO matchmaking greedy best-pair scan */
    while (1) {
        ClientSession *best_a = NULL;
        ClientSession *best_b = NULL;
        int best_diff = INT_MAX;

        for (int i = 0; i < MAX_CLIENTS; ++i) {
            ClientSession *a = &g_sessions[i];
            if (!a->active || !a->conn || a->conn->closing ||
                a->state != CLIENT_STATE_IDLE || !a->lobby_state.is_searching_match) {
                continue;
            }
            int wa = matchmaking_window(now - a->lobby_state.search_start_time);

            for (int j = i + 1; j < MAX_CLIENTS; ++j) {
                ClientSession *b = &g_sessions[j];
                if (!b->active || !b->conn || b->conn->closing ||
                    b->state != CLIENT_STATE_IDLE || !b->lobby_state.is_searching_match) {
                    continue;
                }
                int wb = matchmaking_window(now - b->lobby_state.search_start_time);
                int allowed = (wa > wb) ? wa : wb;
                int diff = abs(a->elo - b->elo);
                if (diff <= allowed && diff < best_diff) {
                    best_diff = diff;
                    best_a = a;
                    best_b = b;
                }
            }
        }

        if (!best_a || !best_b) break;

        if (!match_create_pvp(best_a, best_b, PROTOCOL_DEFAULT_TURN_TIME_SEC,
                              0, NULL, 0, NULL, now)) {
            /* Stop trying this tick if DB / match slots failed */
            break;
        }
    }
}

/* ========================================================================= */
/* Weak Fallback Stubs for Member B Contracts (database.c & match.c)         */
/* Automatically overridden when Member B's strong implementations are linked*/
/* ========================================================================= */

#if defined(__GNUC__) || defined(__clang__)
#define LOBBY_WEAK_SYM __attribute__((weak))
#else
#define LOBBY_WEAK_SYM
#endif

#define STUB_MAX_USERS 256

typedef struct {
    bool active;
    int id;
    char username[USERNAME_MAX_LEN + 1];
    char password_hash[256];
    bool is_bot;
    int elo;
} StubDbUser;

static StubDbUser g_stub_users[STUB_MAX_USERS];
static int g_stub_next_uid = 1;

static bool stub_hash_password(const char *password, char *out_hash, size_t cap) {
    static const char b64[] = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    unsigned char rnd[16];
    int fd = open("/dev/urandom", O_RDONLY);
    if (fd >= 0) {
        ssize_t r = read(fd, rnd, sizeof(rnd));
        close(fd);
        if (r != (ssize_t)sizeof(rnd)) {
            for (size_t i = 0; i < sizeof(rnd); ++i) rnd[i] = (unsigned char)(i * 31 + 7);
        }
    } else {
        for (size_t i = 0; i < sizeof(rnd); ++i) rnd[i] = (unsigned char)(i * 31 + 7);
    }

    char salt[24];
    salt[0] = '$';
    salt[1] = '6';
    salt[2] = '$';
    for (int i = 0; i < 16; ++i) {
        salt[3 + i] = b64[rnd[i] % 64];
    }
    salt[19] = '$';
    salt[20] = '\0';

    struct crypt_data data;
    memset(&data, 0, sizeof(data));
    const char *res = crypt_r(password, salt, &data);
    if (!res || strlen(res) < 20 || strlen(res) >= cap) return false;
    snprintf(out_hash, cap, "%s", res);
    return true;
}

static bool stub_verify_password(const char *password, const char *stored_hash) {
    if (!password || !stored_hash || stored_hash[0] == '\0') return false;
    struct crypt_data data;
    memset(&data, 0, sizeof(data));
    const char *res = crypt_r(password, stored_hash, &data);
    if (!res) return false;
    size_t la = strlen(res), lb = strlen(stored_hash);
    if (la != lb) return false;
    unsigned char diff = 0;
    for (size_t i = 0; i < la; ++i) {
        diff |= (unsigned char)(res[i] ^ stored_hash[i]);
    }
    return (diff == 0);
}

static void stub_seed_bots(DBContext *db) {
    if (g_stub_next_uid > 1) return;
    const struct { const char *name; int elo; BotDifficulty diff; } bots[3] = {
        { BOT_USER_EASY_STR,   BOT_EASY_ELO,   BOT_DIFFICULTY_EASY },
        { BOT_USER_MEDIUM_STR, BOT_MEDIUM_ELO, BOT_DIFFICULTY_MEDIUM },
        { BOT_USER_HARD_STR,   BOT_HARD_ELO,   BOT_DIFFICULTY_HARD }
    };
    for (int i = 0; i < 3; ++i) {
        StubDbUser *u = &g_stub_users[i];
        memset(u, 0, sizeof(*u));
        u->active = true;
        u->id = g_stub_next_uid++;
        snprintf(u->username, sizeof(u->username), "%s", bots[i].name);
        u->is_bot = true;
        u->elo = bots[i].elo;
        if (db) db->bot_user_ids[bots[i].diff] = u->id;
    }
}

static StubDbUser *stub_find_user(const char *username) {
    if (!username) return NULL;
    for (int i = 0; i < STUB_MAX_USERS; ++i) {
        if (g_stub_users[i].active && strcmp(g_stub_users[i].username, username) == 0) {
            return &g_stub_users[i];
        }
    }
    return NULL;
}

LOBBY_WEAK_SYM bool db_load_env(const char *path) { (void)path; return true; }
LOBBY_WEAK_SYM bool db_connect(DBContext *db) {
    memset(g_stub_users, 0, sizeof(g_stub_users));
    g_stub_next_uid = 1;
    stub_seed_bots(db);
    return true;
}
LOBBY_WEAK_SYM bool db_ensure_connected(DBContext *db) { (void)db; return true; }
LOBBY_WEAK_SYM void db_cleanup_incomplete_matches(DBContext *db) { (void)db; }
LOBBY_WEAK_SYM void db_close(DBContext *db) { (void)db; }

LOBBY_WEAK_SYM ProtocolErrorCode db_create_user(DBContext *db, const char *username, const char *password) {
    stub_seed_bots(db);
    if (!username || !password) return ERR_BAD_ARGUMENTS;
    if (stub_find_user(username)) return ERR_USERNAME_TAKEN;
    for (int i = 0; i < STUB_MAX_USERS; ++i) {
        if (!g_stub_users[i].active) {
            StubDbUser *u = &g_stub_users[i];
            memset(u, 0, sizeof(*u));
            u->active = true;
            u->id = g_stub_next_uid++;
            snprintf(u->username, sizeof(u->username), "%s", username);
            if (!stub_hash_password(password, u->password_hash, sizeof(u->password_hash))) {
                u->active = false;
                return ERR_SERVER_ERROR;
            }
            u->elo = DEFAULT_ELO;
            return ERR_NONE;
        }
    }
    return ERR_SERVER_ERROR;
}

LOBBY_WEAK_SYM ProtocolErrorCode db_verify_login(DBContext *db, const char *username, const char *password,
                                                 int *out_user_id, int *out_elo) {
    stub_seed_bots(db);
    StubDbUser *u = stub_find_user(username);
    if (!u || u->is_bot || !stub_verify_password(password, u->password_hash)) {
        return ERR_BAD_CREDENTIALS;
    }
    if (out_user_id) *out_user_id = u->id;
    if (out_elo) *out_elo = u->elo;
    return ERR_NONE;
}

LOBBY_WEAK_SYM ProtocolErrorCode db_change_password(DBContext *db, int user_id,
                                                    const char *old_pass, const char *new_pass) {
    stub_seed_bots(db);
    for (int i = 0; i < STUB_MAX_USERS; ++i) {
        if (g_stub_users[i].active && g_stub_users[i].id == user_id && !g_stub_users[i].is_bot) {
            if (!stub_verify_password(old_pass, g_stub_users[i].password_hash)) {
                return ERR_WRONG_OLD_PASSWORD;
            }
            return stub_hash_password(new_pass, g_stub_users[i].password_hash,
                                      sizeof(g_stub_users[i].password_hash))
                   ? ERR_NONE : ERR_SERVER_ERROR;
        }
    }
    return ERR_SERVER_ERROR;
}

LOBBY_WEAK_SYM ProtocolErrorCode db_get_profile(DBContext *db, const char *username,
                                                ProtocolUserProfile *out_profile) {
    stub_seed_bots(db);
    if (!out_profile) return ERR_SERVER_ERROR;
    StubDbUser *u = stub_find_user(username);
    if (!u) return ERR_PLAYER_NOT_FOUND;
    memset(out_profile, 0, sizeof(*out_profile));
    snprintf(out_profile->username, sizeof(out_profile->username), "%s", u->username);
    out_profile->elo = u->elo;
    return ERR_NONE;
}

LOBBY_WEAK_SYM ProtocolErrorCode db_get_history(DBContext *db, int user_id, const char *mode_filter,
                                                int limit, ProtocolHistoryEntry *out_entries,
                                                int *out_count) {
    (void)db; (void)user_id; (void)mode_filter; (void)limit; (void)out_entries;
    if (out_count) *out_count = 0;
    return ERR_NONE;
}

LOBBY_WEAK_SYM ProtocolErrorCode db_get_game(DBContext *db, int game_id,
                                             char *out_red, char *out_yellow,
                                             PieceColor *out_winner, int *out_moves,
                                             int *out_move_count) {
    (void)db; (void)game_id; (void)out_red; (void)out_yellow;
    (void)out_winner; (void)out_moves; (void)out_move_count;
    return ERR_GAME_NOT_FOUND;
}

LOBBY_WEAK_SYM void match_init_all(DBContext *db) { (void)db; }

LOBBY_WEAK_SYM bool match_create_pvp(ClientSession *red, ClientSession *yellow,
                                     int turn_time_sec, int room_id,
                                     ClientSession *responder, int64_t cmd_id,
                                     const char *cmd_name, int64_t now) {
    (void)red; (void)yellow; (void)turn_time_sec; (void)room_id; (void)cmd_name; (void)now;
    if (responder && responder->conn) {
        network_send_err(responder->conn, cmd_id, true, ERR_SERVER_ERROR);
    }
    return false;
}

LOBBY_WEAK_SYM bool match_create_bot(ClientSession *human, BotDifficulty diff,
                                     int turn_time_sec, bool human_is_red,
                                     int64_t cmd_id, const char *cmd_name, int64_t now) {
    (void)diff; (void)turn_time_sec; (void)human_is_red; (void)cmd_name; (void)now;
    if (human && human->conn) {
        network_send_err(human->conn, cmd_id, true, ERR_SERVER_ERROR);
    }
    return false;
}

LOBBY_WEAK_SYM void match_handle_command(ClientSession *sender, const char *cmd, int64_t cmd_id,
                                         const cJSON *msg, int64_t now) {
    (void)cmd; (void)msg; (void)now;
    if (sender && sender->conn) {
        network_send_err(sender->conn, cmd_id, true, ERR_INVALID_STATE);
    }
}

LOBBY_WEAK_SYM void match_handle_rematch(ClientSession *sender, int64_t cmd_id, int64_t now) {
    (void)now;
    if (sender && sender->conn) {
        network_send_err(sender->conn, cmd_id, true, ERR_INVALID_STATE);
    }
}

LOBBY_WEAK_SYM void match_handle_rematch_decline(ClientSession *sender, int64_t cmd_id) {
    if (sender && sender->conn) {
        network_send_err(sender->conn, cmd_id, true, ERR_NO_PENDING_OFFER);
    }
}

LOBBY_WEAK_SYM void match_invalidate_rematch_on_leave_idle(ClientSession *leaver) { (void)leaver; }
LOBBY_WEAK_SYM void match_on_disconnect(ClientSession *leaver) { (void)leaver; }
LOBBY_WEAK_SYM void match_tick_timers(int64_t now) { (void)now; }
