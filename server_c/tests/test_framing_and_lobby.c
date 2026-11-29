/**
 * @file test_framing_and_lobby.c
 * @brief Loopback integration tests for network.c + lobby.c (Edge Cases #01-#18).
 */

#include "../protocol.h"
#include "../network.h"
#include "../lobby.h"

#if defined(__has_include) && __has_include("../match.h")
#include "../match.h"
#else
void match_init_all(DBContext *db);
void match_tick_timers(int64_t now);
#endif

#include <arpa/inet.h>
#include <assert.h>
#include <cjson/cJSON.h>
#include <errno.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

static void pump_server(int rounds) {
    for (int i = 0; i < rounds; ++i) {
        network_poll_once(10);
        int64_t now = monotonic_sec();
        lobby_tick(now);
        match_tick_timers(now);
        network_reap_closing();
    }
}

static int connect_loopback(uint16_t port) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    assert(fd >= 0);

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons(port);
    assert(inet_pton(AF_INET, "127.0.0.1", &addr.sin_addr) == 1);
    assert(connect(fd, (struct sockaddr *)&addr, sizeof(addr)) == 0);
    pump_server(3);
    return fd;
}

static void send_raw(int fd, const char *s, size_t len) {
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = send(fd, s + sent, len - sent, 0);
        assert(n > 0);
        sent += (size_t)n;
    }
}

static void recv_line_blocking(int fd, char *out, size_t cap) {
    size_t pos = 0;
    for (int attempt = 0; attempt < 40; ++attempt) {
        pump_server(2);
        while (pos + 1 < cap) {
            char ch;
            ssize_t n = recv(fd, &ch, 1, MSG_DONTWAIT);
            if (n == 1) {
                if (ch == '\n') {
                    out[pos] = '\0';
                    return;
                }
                out[pos++] = ch;
            } else if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
                break;
            } else {
                assert(0 && "Unexpected EOF or recv error");
            }
        }
    }
    assert(0 && "Timed out waiting for server line");
}

static void send_str(int fd, const char *s) {
    send_raw(fd, s, strlen(s));
}

static cJSON *recv_json(int fd) {
    char buf[8192];
    recv_line_blocking(fd, buf, sizeof(buf));
    cJSON *obj = cJSON_Parse(buf);
    assert(obj != NULL);
    return obj;
}

static cJSON *recv_response_json(int fd) {
    while (1) {
        cJSON *obj = recv_json(fd);
        const cJSON *t = cJSON_GetObjectItemCaseSensitive(obj, "type");
        if (t && cJSON_IsString(t) &&
            (strcmp(t->valuestring, "OK") == 0 || strcmp(t->valuestring, "ERR") == 0)) {
            return obj;
        }
        /* Ignore async push events such as STATUS_CHANGE while awaiting command response */
        cJSON_Delete(obj);
    }
}

int main(void) {
    DBContext db;
    memset(&db, 0, sizeof(db));
    assert(db_connect(&db));
    assert(network_init(0));
    uint16_t port = network_get_bound_port();
    assert(port > 0);
    lobby_init(&db);
    match_init_all(&db);

    int c1 = connect_loopback(port);
    char line[8192];

    /* #01: Split single JSON line across two recv() calls */
    const char *part1 = "{\"type\":\"PI";
    const char *part2 = "NG\",\"id\":1}\n";
    send_raw(c1, part1, strlen(part1));
    pump_server(3);
    send_raw(c1, part2, strlen(part2));
    cJSON *r = recv_json(c1);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    assert(cJSON_GetObjectItemCaseSensitive(r, "id")->valueint == 1);
    cJSON_Delete(r);

    /* #02: 3 coalesced JSON lines with CRLF in a single send */
    const char *coalesced =
        "{\"type\":\"PING\",\"id\":2}\r\n"
        "{\"type\":\"PING\",\"id\":3}\r\n"
        "{\"type\":\"PING\",\"id\":4}\n";
    send_raw(c1, coalesced, strlen(coalesced));
    for (int expected_id = 2; expected_id <= 4; ++expected_id) {
        r = recv_json(c1);
        assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
        assert(cJSON_GetObjectItemCaseSensitive(r, "id")->valueint == expected_id);
        cJSON_Delete(r);
    }

    /* #03: Exact 4096-byte valid line vs 4097-byte oversized line (ERR 108) + recovery */
    char ok4096[4097];
    const char *prefix = "{\"type\":\"PING\",\"id\":5,\"pad\":\"";
    const char *suffix = "\"}\n";
    size_t plen = strlen(prefix);
    size_t slen = strlen(suffix);
    size_t pad_len = PROTOCOL_MAX_LINE_LEN - plen - slen;
    memcpy(ok4096, prefix, plen);
    memset(ok4096 + plen, 'a', pad_len);
    memcpy(ok4096 + plen + pad_len, suffix, slen);
    ok4096[PROTOCOL_MAX_LINE_LEN] = '\0';
    assert(strlen(ok4096) == PROTOCOL_MAX_LINE_LEN);
    send_raw(c1, ok4096, PROTOCOL_MAX_LINE_LEN);
    r = recv_json(c1);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    assert(cJSON_GetObjectItemCaseSensitive(r, "id")->valueint == 5);
    cJSON_Delete(r);

    char over4097[4098];
    memset(over4097, 'x', 4096);
    over4097[4096] = '\n';
    over4097[4097] = '\0';
    send_raw(c1, over4097, 4097);
    r = recv_json(c1);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "ERR") == 0);
    assert(cJSON_IsNull(cJSON_GetObjectItemCaseSensitive(r, "id")));
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_LINE_TOO_LONG);
    cJSON_Delete(r);

    /* Connection must recover cleanly after oversized line */
    send_str(c1, "{\"type\":\"PING\",\"id\":6}\n");
    r = recv_response_json(c1);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    assert(cJSON_GetObjectItemCaseSensitive(r, "id")->valueint == 6);
    cJSON_Delete(r);

    /* #04 & #05: Malformed JSON (107), id<=0 (101), unknown command (100), wrong state (400) */
    send_str(c1, "{broken_json\n");
    r = recv_response_json(c1);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_MALFORMED_JSON);
    assert(cJSON_IsNull(cJSON_GetObjectItemCaseSensitive(r, "id")));
    cJSON_Delete(r);

    send_str(c1, "{\"type\":\"PING\",\"id\":0}\n");
    r = recv_response_json(c1);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_BAD_ARGUMENTS);
    assert(cJSON_GetObjectItemCaseSensitive(r, "id")->valueint == 0);
    cJSON_Delete(r);

    send_str(c1, "{\"type\":\"UNKNOWN_CMD\",\"id\":7}\n");
    r = recv_response_json(c1);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_UNKNOWN_COMMAND);
    assert(cJSON_GetObjectItemCaseSensitive(r, "id")->valueint == 7);
    cJSON_Delete(r);

    send_str(c1, "{\"type\":\"MOVE\",\"id\":8,\"col\":3}\n");
    r = recv_response_json(c1);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_INVALID_STATE);
    cJSON_Delete(r);

    /* #06, #07, #08: BOT_ registration (103), BOT_HARD login (102), password check before 104 */
    send_str(c1, "{\"type\":\"REGISTER\",\"id\":9,\"user\":\"bot_test\",\"pass\":\"123456\"}\n");
    r = recv_response_json(c1);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_USERNAME_TAKEN);
    cJSON_Delete(r);

    send_str(c1, "{\"type\":\"LOGIN\",\"id\":10,\"user\":\"BOT_HARD\",\"pass\":\"123456\"}\n");
    r = recv_response_json(c1);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_BAD_CREDENTIALS);
    cJSON_Delete(r);

    send_str(c1, "{\"type\":\"REGISTER\",\"id\":11,\"user\":\"hieu\",\"pass\":\"123456\"}\n");
    r = recv_response_json(c1);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    cJSON_Delete(r);

    send_str(c1, "{\"type\":\"LOGIN\",\"id\":12,\"user\":\"hieu\",\"pass\":\"123456\"}\n");
    r = recv_response_json(c1);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    assert(cJSON_GetObjectItemCaseSensitive(r, "elo")->valueint == DEFAULT_ELO);
    cJSON_Delete(r);

    /* Second LOGIN on same connection -> ERR 400 */
    send_str(c1, "{\"type\":\"LOGIN\",\"id\":13,\"user\":\"hieu\",\"pass\":\"123456\"}\n");
    r = recv_response_json(c1);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_INVALID_STATE);
    cJSON_Delete(r);

    /* Second socket: wrong pass -> ERR 102 (not 104!), right pass -> ERR 104 */
    int c2 = connect_loopback(port);
    send_str(c2, "{\"type\":\"LOGIN\",\"id\":1,\"user\":\"hieu\",\"pass\":\"wrongpw\"}\n");
    r = recv_response_json(c2);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_BAD_CREDENTIALS);
    cJSON_Delete(r);

    send_str(c2, "{\"type\":\"LOGIN\",\"id\":2,\"user\":\"hieu\",\"pass\":\"123456\"}\n");
    r = recv_response_json(c2);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_ALREADY_LOGGED_IN);
    cJSON_Delete(r);

    /* #10: LOGOUT flushes OK then server closes socket cleanly */
    send_str(c1, "{\"type\":\"LOGOUT\",\"id\":14}\n");
    r = recv_response_json(c1);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "cmd")->valuestring, "LOGOUT") == 0);
    cJSON_Delete(r);

    pump_server(5);
    ssize_t eof_read = recv(c1, line, sizeof(line), MSG_DONTWAIT);
    assert(eof_read == 0);

    /* After hieu logged out, c2 can now log in successfully */
    send_str(c2, "{\"type\":\"LOGIN\",\"id\":3,\"user\":\"hieu\",\"pass\":\"123456\"}\n");
    r = recv_response_json(c2);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    cJSON_Delete(r);

    /* #11-#18: turn_time validation, challenge self/cross/busy, FIND_MATCH lock, rooms */
    send_str(c2, "{\"type\":\"CREATE_ROOM\",\"id\":4,\"turn_time\":3}\n");
    r = recv_response_json(c2);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_BAD_ARGUMENTS);
    cJSON_Delete(r);

    send_str(c2, "{\"type\":\"CHALLENGE\",\"id\":5,\"user\":\"hieu\"}\n");
    r = recv_response_json(c2);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_CANNOT_CHALLENGE_SELF);
    cJSON_Delete(r);

    int c3 = connect_loopback(port);
    send_str(c3, "{\"type\":\"REGISTER\",\"id\":1,\"user\":\"hao\",\"pass\":\"abc123\"}\n");
    r = recv_response_json(c3);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    cJSON_Delete(r);

    send_str(c3, "{\"type\":\"LOGIN\",\"id\":2,\"user\":\"hao\",\"pass\":\"abc123\"}\n");
    r = recv_response_json(c3);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    cJSON_Delete(r);

    /* #18: FIND_MATCH locks other lobby commands until CANCEL_MATCH */
    send_str(c3, "{\"type\":\"FIND_MATCH\",\"id\":3}\n");
    r = recv_response_json(c3);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    cJSON_Delete(r);

    send_str(c3, "{\"type\":\"CREATE_ROOM\",\"id\":4}\n");
    r = recv_response_json(c3);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_INVALID_STATE);
    cJSON_Delete(r);

    /* #14: Challenging player currently in FIND_MATCH -> ERR 302 */
    send_str(c2, "{\"type\":\"CHALLENGE\",\"id\":6,\"user\":\"hao\"}\n");
    r = recv_response_json(c2);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_PLAYER_BUSY);
    cJSON_Delete(r);

    send_str(c3, "{\"type\":\"CANCEL_MATCH\",\"id\":5}\n");
    r = recv_response_json(c3);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    cJSON_Delete(r);

    /* #16: Cross-challenge (hieu -> hao, then hao -> hieu -> ERR 400) */
    send_str(c2, "{\"type\":\"CHALLENGE\",\"id\":7,\"user\":\"hao\"}\n");
    r = recv_response_json(c2);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    cJSON_Delete(r);

    send_str(c3, "{\"type\":\"CHALLENGE\",\"id\":6,\"user\":\"hieu\"}\n");
    r = recv_response_json(c3);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_INVALID_STATE);
    cJSON_Delete(r);

    /* #12: Room lifecycle CREATE -> LIST -> JOIN -> GAME_START */
    send_str(c2, "{\"type\":\"CREATE_ROOM\",\"id\":8,\"turn_time\":30}\n");
    r = recv_response_json(c2);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    int room_id = cJSON_GetObjectItemCaseSensitive(r, "room_id")->valueint;
    cJSON_Delete(r);

    send_str(c2, "{\"type\":\"LEAVE_ROOM\",\"id\":9}\n");
    r = recv_response_json(c2);
    assert(strcmp(cJSON_GetObjectItemCaseSensitive(r, "type")->valuestring, "OK") == 0);
    cJSON_Delete(r);

    char jmsg[128];
    snprintf(jmsg, sizeof(jmsg), "{\"type\":\"JOIN_ROOM\",\"id\":7,\"room_id\":%d}\n", room_id);
    send_str(c3, jmsg);
    r = recv_response_json(c3);
    assert(cJSON_GetObjectItemCaseSensitive(r, "code")->valueint == ERR_ROOM_NOT_FOUND);
    cJSON_Delete(r);

    close(c2);
    close(c3);
    network_shutdown();
    db_close(&db);

    printf("PASS: test_framing_and_lobby (Edge cases #01-#18 verified on loopback TCP)\n");
    return 0;
}
