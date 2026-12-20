/** Protocol edge cases #19-#29/#31/#32 with controlled time and DB failures. */
#include "match.h"
#include "game_engine.h"
#include <assert.h>
#include <stdio.h>

static ClientSession a, b;
static ClientConn ac, bc;
static DBContext db;
static bool fail_create, fail_finish;
static int next_game, finishes, persisted_moves;
static GameOverReason saved_reason;
static struct { ClientConn *conn; cJSON *obj; } events[2048];
static int event_count;

static void clear_events(void) {
    for (int i = 0; i < event_count; ++i) cJSON_Delete(events[i].obj);
    event_count = 0;
}
bool network_send_json(ClientConn *conn, const cJSON *obj) {
    assert(event_count < 2048);
    events[event_count].conn = conn;
    events[event_count++].obj = cJSON_Duplicate(obj, 1);
    return true;
}
bool network_send_ok(ClientConn *conn, int64_t id, const char *cmd, cJSON *extra) {
    cJSON *obj = extra ? extra : cJSON_CreateObject();
    cJSON_AddStringToObject(obj, "type", "OK");
    cJSON_AddStringToObject(obj, "cmd", cmd);
    cJSON_AddNumberToObject(obj, "id", (double)id);
    bool result = network_send_json(conn, obj);
    cJSON_Delete(obj);
    return result;
}
bool network_send_err(ClientConn *conn, int64_t id, bool has_id, ProtocolErrorCode code) {
    (void)has_id;
    cJSON *obj = cJSON_CreateObject();
    cJSON_AddStringToObject(obj, "type", "ERR");
    cJSON_AddNumberToObject(obj, "id", (double)id);
    cJSON_AddNumberToObject(obj, "code", code);
    bool result = network_send_json(conn, obj);
    cJSON_Delete(obj);
    return result;
}
bool db_ensure_connected(DBContext *ctx) { (void)ctx; return !fail_create; }
ProtocolErrorCode db_match_create(DBContext *ctx, int r, int y, int time, bool bot, int *id) {
    (void)ctx; (void)r; (void)y; (void)time; (void)bot;
    if (fail_create) return ERR_SERVER_ERROR;
    *id = ++next_game;
    return ERR_NONE;
}
ProtocolErrorCode db_match_finish(DBContext *ctx, int id, int red, int yellow, bool bot,
    PieceColor winner, GameOverReason reason, int rd, int yd, const int *moves, int count) {
    (void)ctx; (void)id; (void)red; (void)yellow; (void)bot;
    (void)winner; (void)rd; (void)yd; (void)moves;
    ++finishes; persisted_moves = count; saved_reason = reason;
    return fail_finish ? ERR_SERVER_ERROR : ERR_NONE;
}
ClientSession *lobby_find_session_by_username(const char *name) {
    if (a.active && !strcmp(a.username, name)) return &a;
    if (b.active && !strcmp(b.username, name)) return &b;
    return NULL;
}
void lobby_on_match_started(ClientSession *red, ClientSession *yellow, int index, int room) {
    ClientSession *p[] = {red, yellow};
    for (int i = 0; i < 2; ++i) if (p[i]) {
        p[i]->state = CLIENT_STATE_IN_GAME;
        p[i]->current_match_index = index; p[i]->current_room_id = room;
        memset(&p[i]->rematch, 0, sizeof(p[i]->rematch));
    }
}
void lobby_on_match_ended(ClientSession *red, const char *rn, ClientSession *yellow, const char *yn, int room, int time) {
    (void)room;
    ClientSession *p[] = {red, yellow};
    const char *names[] = {yn, rn};
    for (int i = 0; i < 2; ++i) if (p[i]) {
        p[i]->state = CLIENT_STATE_IDLE; p[i]->current_match_index = -1; p[i]->current_room_id = 0;
        memset(&p[i]->rematch, 0, sizeof(p[i]->rematch));
        snprintf(p[i]->rematch.last_opponent, 17, "%s", names[i]);
        p[i]->rematch.last_color = i == 0 ? PIECE_RED : PIECE_YELLOW;
        p[i]->rematch.last_turn_time_sec = time; p[i]->rematch.rematch_available = true;
    }
}
static cJSON *last(ClientSession *p, const char *type) {
    for (int i = event_count - 1; i >= 0; --i)
        if (events[i].conn == p->conn && !strcmp(cJSON_GetObjectItem(events[i].obj, "type")->valuestring, type))
            return events[i].obj;
    return NULL;
}
static const char *str(cJSON *obj, const char *key) {
    assert(obj); cJSON *field = cJSON_GetObjectItem(obj, key); assert(cJSON_IsString(field)); return field->valuestring;
}
static int num(cJSON *obj, const char *key) {
    assert(obj); cJSON *field = cJSON_GetObjectItem(obj, key); assert(cJSON_IsNumber(field)); return field->valueint;
}
static void command(ClientSession *p, const char *cmd, const char *args, int64_t now) {
    clear_events(); cJSON *msg = cJSON_Parse(args ? args : "{}"); assert(msg);
    match_handle_command(p, cmd, 7, msg, now); cJSON_Delete(msg);
}
static void move(ClientSession *p, int col, int64_t now) {
    char args[40]; snprintf(args, sizeof(args), "{\"col\":%d}", col);
    command(p, CMD_MOVE, args, now);
    assert(last(p, "OK"));
}
static void reset(void) {
    clear_events(); memset(&a, 0, sizeof(a)); memset(&b, 0, sizeof(b));
    memset(&ac, 0, sizeof(ac)); memset(&bc, 0, sizeof(bc));
    a.active = b.active = ac.active = bc.active = true;
    a.conn = &ac; b.conn = &bc; a.user_id = 10; b.user_id = 11;
    strcpy(a.username, "alice"); strcpy(b.username, "bob"); a.elo = b.elo = 1200;
    a.state = b.state = CLIENT_STATE_IDLE; a.current_match_index = b.current_match_index = -1;
    db.bot_user_ids[1] = 1; db.bot_user_ids[2] = 2; db.bot_user_ids[3] = 3;
    fail_create = fail_finish = false; finishes = persisted_moves = 0;
    match_init_all(&db);
}
static void start(int time) {
    assert(match_create_pvp(&a, &b, time, 0, &b, 1, CMD_ACCEPT, 100)); clear_events();
}

int main(void) {
    reset(); fail_create = true;
    a.state = CLIENT_STATE_IN_ROOM; a.current_room_id = 8;
    a.rematch.rematch_available = true; b.rematch.rematch_offered = true;
    ClientSession before_a = a, before_b = b;
    assert(!match_create_pvp(&a,&b,30,8,&b,1,CMD_JOIN_ROOM,100));
    assert(!memcmp(&a,&before_a,sizeof(a)) && !memcmp(&b,&before_b,sizeof(b)));
    assert(num(last(&b,"ERR"),"code") == 500 && !last(&a,EVT_GAME_START));
    fail_create = false; clear_events();
    assert(match_create_pvp(&a,&b,30,8,&b,1,CMD_JOIN_ROOM,100));
    assert(!strcmp(str(events[0].obj,"type"),"OK") && num(events[0].obj,"room_id") == 8);
    assert(!strcmp(str(events[1].obj,"type"),EVT_ROOM_JOINED));
    assert(a.state == CLIENT_STATE_IN_GAME && b.state == CLIENT_STATE_IN_GAME);

    reset(); start(30);
    command(&b,CMD_MOVE,"{\"col\":\"bad\"}",101); assert(num(last(&b,"ERR"),"code") == 201);
    command(&a,CMD_MOVE,"{\"col\":true}",101); assert(num(last(&a,"ERR"),"code") == 101);
    command(&a,CMD_MOVE,"{\"col\":0.5}",101); assert(num(last(&a,"ERR"),"code") == 101);
    command(&a,CMD_MOVE,"{\"col\":1e100}",101); assert(num(last(&a,"ERR"),"code") == 202);
    command(&a,CMD_MOVE,"{}",101); assert(num(last(&a,"ERR"),"code") == 101);
    for (int i = 0; i < 6; ++i) move(i%2 ? &b : &a, 0, 102+i);
    command(&a,CMD_MOVE,"{\"col\":0}",110); assert(num(last(&a,"ERR"),"code") == 203);
    command(&a,CMD_SYNC,NULL,111);
    cJSON *board = cJSON_GetObjectItem(last(&a,"OK"),"board");
    assert(!strcmp(cJSON_GetArrayItem(board,0)->valuestring,"Y......"));
    assert(!strcmp(cJSON_GetArrayItem(board,5)->valuestring,"R......"));
    assert(!strcmp(str(last(&a,"OK"),"turn"),"RED"));

    reset(); start(30);
    for (int i = 0; i < 6; ++i) move(i%2 ? &b : &a, i%2 ? 1 : 0, 101+i);
    move(&a,0,107);
    assert(event_count == 4 && !strcmp(str(events[0].obj,"type"),"OK"));
    assert(!strcmp(str(events[1].obj,"type"),EVT_OPP_MOVE));
    assert(!strcmp(str(events[2].obj,"type"),EVT_GAME_OVER));
    assert(!strcmp(str(last(&a,EVT_GAME_OVER),"result"),"WIN"));
    assert(a.elo == 1216 && b.elo == 1184 && persisted_moves == 7 && finishes == 1);
    assert(a.state == CLIENT_STATE_IDLE && b.state == CLIENT_STATE_IDLE);

    /* Legal alternating sequence: no four-in-a-row before the 42nd move. */
    reset(); start(0);
    const int draw_moves[] = {0,3,2,1,3,5,4,5,0,4,4,3,4,1,5,6,2,6,4,5,0,2,5,5,2,0,3,2,1,3,2,6,3,0,0,4,6,6,6,1,1,1};
    for (int n = 0; n < 42; ++n) move(n%2 ? &b : &a,draw_moves[n],101+n);
    assert(saved_reason == GAME_OVER_REASON_BOARD_FULL && persisted_moves == 42);
    assert(!strcmp(str(last(&a,EVT_GAME_OVER),"result"),"DRAW"));

    reset(); start(5);
    command(&a,CMD_DRAW_OFFER,NULL,101); assert(last(&b,EVT_DRAW_OFFERED));
    command(&a,CMD_DRAW_ACCEPT,NULL,101); assert(num(last(&a,"ERR"),"code") == 403);
    command(&b,CMD_DRAW_OFFER,NULL,101); assert(num(last(&b,"ERR"),"code") == 400);
    move(&a,2,102);
    command(&b,CMD_DRAW_ACCEPT,NULL,103); assert(num(last(&b,"ERR"),"code") == 403);
    command(&b,CMD_PAUSE_OFFER,NULL,103); assert(last(&a,EVT_PAUSE_OFFERED));
    command(&b,CMD_PAUSE_ACCEPT,NULL,103); assert(num(last(&b,"ERR"),"code") == 403);
    command(&a,CMD_PAUSE_ACCEPT,NULL,104); assert(last(&a,EVT_PAUSED) && last(&b,EVT_PAUSED));
    command(&a,CMD_MOVE,"{\"col\":true}",105); assert(num(last(&a,"ERR"),"code") == 400);
    command(&b,CMD_DRAW_OFFER,NULL,105); assert(num(last(&b,"ERR"),"code") == 400);
    command(&b,CMD_PAUSE_OFFER,NULL,105); assert(num(last(&b,"ERR"),"code") == 400);
    clear_events(); match_tick_timers(163); assert(!event_count);
    match_tick_timers(164); assert(last(&a,EVT_RESUMED) && finishes == 0);
    clear_events(); match_tick_timers(166); assert(finishes == 0);
    match_tick_timers(167); assert(saved_reason == GAME_OVER_REASON_TIMEOUT);
    assert(!strcmp(str(last(&b,EVT_GAME_OVER),"result"),"LOSS"));

    reset(); start(5);
    command(&a,CMD_PAUSE_OFFER,NULL,101); command(&b,CMD_PAUSE_ACCEPT,NULL,102);
    command(&a,CMD_RESUME,NULL,112); assert(last(&a,EVT_RESUMED));
    clear_events(); match_tick_timers(114); assert(!event_count);
    match_tick_timers(115); assert(saved_reason == GAME_OVER_REASON_TIMEOUT);

    reset(); start(0); match_tick_timers(1000000); assert(finishes == 0);
    command(&a,CMD_PAUSE_DECLINE,NULL,101); assert(num(last(&a,"ERR"),"code") == 403);
    command(&a,CMD_PAUSE_OFFER,NULL,101); command(&b,CMD_PAUSE_DECLINE,NULL,102); assert(last(&a,EVT_PAUSE_DECLINED));
    command(&a,CMD_RESUME,NULL,103); assert(num(last(&a,"ERR"),"code") == 400);
    command(&a,CMD_DRAW_OFFER,NULL,104); command(&b,CMD_DRAW_DECLINE,NULL,104); assert(last(&a,EVT_DRAW_DECLINED));
    command(&b,CMD_DRAW_OFFER,NULL,104); command(&a,CMD_DRAW_ACCEPT,NULL,105);
    assert(saved_reason == GAME_OVER_REASON_DRAW_AGREED);

    reset(); start(5);
    command(&a,CMD_MOVE,"{\"col\":2}",105);
    assert(saved_reason == GAME_OVER_REASON_TIMEOUT && persisted_moves == 0);
    assert(num(last(&a,"ERR"),"code") == 400 && a.state == CLIENT_STATE_IDLE);

    reset(); start(17); command(&a,CMD_RESIGN,NULL,101);
    clear_events(); match_handle_rematch(&a,1,102); assert(last(&b,EVT_REMATCH_OFFERED));
    clear_events(); match_handle_rematch(&a,2,102); assert(num(last(&a,"ERR"),"code") == 400);
    clear_events(); match_handle_rematch_decline(&a,3); assert(num(last(&a,"ERR"),"code") == 403);
    fail_create = true; before_a=a; before_b=b;
    clear_events(); match_handle_rematch(&b,4,103);
    assert(num(last(&b,"ERR"),"code") == 500 && !memcmp(&a,&before_a,sizeof(a)) && !memcmp(&b,&before_b,sizeof(b)));
    fail_create = false; clear_events(); match_handle_rematch(&b,5,103);
    assert(!last(&a,EVT_REMATCH_DECLINED) && !last(&b,EVT_REMATCH_DECLINED));
    assert(!strcmp(str(last(&a,EVT_GAME_START),"color"),"YELLOW"));
    assert(num(last(&b,EVT_GAME_START),"turn_time") == 17);
    command(&a,CMD_RESIGN,NULL,104); clear_events(); match_handle_rematch(&a,1,105);
    clear_events(); match_handle_rematch_decline(&b,2); assert(last(&a,EVT_REMATCH_DECLINED));
    assert(!a.rematch.rematch_available && !b.rematch.rematch_available);

    reset(); start(30); command(&a,CMD_RESIGN,NULL,101); clear_events(); match_handle_rematch(&a,1,102);
    clear_events(); match_invalidate_rematch_on_leave_idle(&a);
    assert(!a.rematch.rematch_available && !b.rematch.rematch_available && last(&b,EVT_REMATCH_DECLINED));
    a.state = CLIENT_STATE_IN_ROOM; clear_events(); match_handle_rematch(&b,2,103); assert(num(last(&b,"ERR"),"code") == 400);
    a.active = false; clear_events(); match_handle_rematch(&b,3,103); assert(num(last(&b,"ERR"),"code") == 301);

    reset(); start(30); clear_events(); match_on_disconnect(&a);
    assert(saved_reason == GAME_OVER_REASON_DISCONNECT && !strcmp(str(last(&b,EVT_GAME_OVER),"result"),"WIN"));
    assert(!b.rematch.rematch_available);
    reset(); start(30); fail_finish = true;
    command(&a,CMD_RESIGN,NULL,101);
    assert(a.state == CLIENT_STATE_IDLE && b.state == CLIENT_STATE_IDLE && a.elo == 1200 && b.elo == 1200);
    assert(num(last(&b,EVT_GAME_OVER),"elo_delta") == 0 && num(last(&a,EVT_GAME_OVER),"new_elo") == 1200);

    reset(); assert(match_create_bot(&a,BOT_DIFFICULTY_EASY,30,true,1,CMD_PLAY_BOT,100));
    command(&a,CMD_DRAW_OFFER,NULL,101); assert(num(last(&a,"ERR"),"code") == 400);
    command(&a,CMD_PAUSE_OFFER,NULL,101); assert(last(&a,EVT_PAUSED));
    command(&a,CMD_RESUME,NULL,102); assert(last(&a,EVT_RESUMED));
    move(&a,0,103); assert(last(&a,EVT_OPP_MOVE));
    command(&a,CMD_RESIGN,NULL,104); assert(num(last(&a,EVT_GAME_OVER),"elo_delta") == 0);
    clear_events(); fail_create = true; before_a = a; match_handle_rematch(&a,2,105);
    assert(num(last(&a,"ERR"),"code") == 500 && !memcmp(&a,&before_a,sizeof(a)));
    clear_events(); fail_create = false; match_handle_rematch(&a,3,105);
    assert(event_count == 3 && !strcmp(str(events[0].obj,"type"),"OK"));
    assert(!strcmp(str(events[1].obj,"type"),EVT_GAME_START) && !strcmp(str(events[1].obj,"color"),"YELLOW"));
    assert(!strcmp(str(events[2].obj,"type"),EVT_OPP_MOVE));

    for (int diff = BOT_DIFFICULTY_EASY; diff <= BOT_DIFFICULTY_HARD; ++diff) {
        reset(); assert(match_create_bot(&a,(BotDifficulty)diff,30,true,1,CMD_PLAY_BOT,100));
        for (int n = 0; n < 4; ++n) move(&a,0,101+n);
        assert(saved_reason == GAME_OVER_REASON_CONNECT4 && persisted_moves == 7);
        int expected[] = {0,3,16,29};
        assert(num(last(&a,EVT_GAME_OVER),"elo_delta") == expected[diff]);
    }

    /* Hard cap is enforced before writing to DB and released slots can be reused. */
    reset();
    static ClientSession crowd[MAX_ACTIVE_MATCHES * 2];
    static ClientConn sockets[MAX_ACTIVE_MATCHES * 2];
    for (int i = 0; i < MAX_ACTIVE_MATCHES * 2; ++i) {
        crowd[i] = a; crowd[i].conn = &sockets[i]; crowd[i].user_id = 100+i;
        snprintf(crowd[i].username, sizeof(crowd[i].username), "user%d", i);
    }
    for (int i = 0; i < MAX_ACTIVE_MATCHES; ++i)
        assert(match_create_pvp(&crowd[i*2],&crowd[i*2+1],0,0,NULL,0,NULL,100));
    int previous_game = next_game;
    clear_events();
    assert(!match_create_pvp(&a,&b,30,0,&b,1,CMD_ACCEPT,100));
    assert(next_game == previous_game && num(last(&b,"ERR"),"code") == 500);
    command(&crowd[0],CMD_RESIGN,NULL,101);
    assert(match_create_pvp(&a,&b,30,0,&b,1,CMD_ACCEPT,102));
    clear_events();
    puts("match: PASS (DB-first, MOVE precedence/order, draw, SYNC, controls, timers, disconnect, rematch, Bot, DB failure fallback)");
    return 0;
}
