/** PostgreSQL persistence (Owner: B). DBContext must be zero-initialized. */
#include "database.h"
#include <libpq-fe.h>
#include <crypt.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

/* Never retry statements automatically: a lost COMMIT response is ambiguous. */
static PGresult *query(DBContext *db, const char *sql, int n, const char *const *p) {
    return PQexecParams(db->conn, sql, n, NULL, p, NULL, NULL, 0);
}

static bool command(DBContext *db, const char *sql, int n, const char *const *p) {
    PGresult *r = query(db, sql, n, p);
    bool ok = r && PQresultStatus(r) == PGRES_COMMAND_OK;
    PQclear(r);
    return ok;
}

static char *trim(char *s) {
    while (isspace((unsigned char)*s)) ++s;
    size_t n = strlen(s);
    while (n && isspace((unsigned char)s[n - 1])) s[--n] = '\0';
    return s;
}

bool db_load_env(const char *path) {
    if (!path) return false;
    FILE *f = fopen(path, "r");
    if (!f) return false;
    const char *keys[] = {"PGHOST", "PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE",
                          "PGCONNECT_TIMEOUT", "PGSSLMODE"};
    char *line = NULL;
    size_t cap = 0;
    bool ok = true;
    while (getline(&line, &cap, f) >= 0) {
        char *key = trim(line);
        if (!*key || *key == '#') continue;
        char *eq = strchr(key, '=');
        if (!eq) { ok = false; break; }
        *eq = '\0';
        key = trim(key);
        char *value = trim(eq + 1);
        size_t n = strlen(value);
        if (n && (*value == '\'' || *value == '"')) {
            if (n < 2 || value[n - 1] != *value) { ok = false; break; }
            value[n - 1] = '\0';
            ++value;
        }
        bool known = false;
        for (size_t i = 0; i < sizeof(keys) / sizeof(keys[0]); ++i)
            if (strcmp(key, keys[i]) == 0) known = true;
        /* Existing process environment takes priority over the local file. */
        if (!known || setenv(key, value, 0) != 0) { ok = false; break; }
    }
    if (ferror(f)) ok = false;
    free(line);
    fclose(f);
    return ok;
}

static bool load_bots(DBContext *db) {
    const char *names[] = {BOT_USER_EASY_STR, BOT_USER_MEDIUM_STR, BOT_USER_HARD_STR};
    PGresult *r = query(db, "SELECT username,id FROM users WHERE is_bot AND username IN ($1,$2,$3)", 3, names);
    memset(db->bot_user_ids, 0, sizeof(db->bot_user_ids));
    bool ok = r && PQresultStatus(r) == PGRES_TUPLES_OK && PQntuples(r) == 3;
    if (ok) {
        for (int row = 0; row < 3; ++row)
            for (int i = 0; i < 3; ++i)
                if (!strcmp(PQgetvalue(r, row, 0), names[i]))
                    db->bot_user_ids[i + 1] = atoi(PQgetvalue(r, row, 1));
        for (int i = 1; i <= 3; ++i) if (db->bot_user_ids[i] <= 0) ok = false;
    }
    PQclear(r);
    return ok;
}

bool db_connect(DBContext *db) {
    if (!db) return false;
    db_close(db);
    const char *keys[] = {"connect_timeout", NULL};
    const char *values[] = {getenv("PGCONNECT_TIMEOUT") ? getenv("PGCONNECT_TIMEOUT") : "3", NULL};
    db->conn = PQconnectdbParams(keys, values, 0);
    if (!db->conn || PQstatus(db->conn) != CONNECTION_OK || !load_bots(db)) {
        db_close(db);
        return false;
    }
    return true;
}

bool db_ensure_connected(DBContext *db) {
    if (!db) return false;
    if (!db->conn) return db_connect(db);
    if (PQstatus(db->conn) == CONNECTION_OK) return true;
    PQreset(db->conn);
    return PQstatus(db->conn) == CONNECTION_OK && load_bots(db);
}

void db_cleanup_incomplete_matches(DBContext *db) {
    if (!db_ensure_connected(db) ||
        !command(db, "DELETE FROM matches WHERE ended_at IS NULL", 0, NULL))
        fprintf(stderr, "[database] Could not clean incomplete matches.\n");
}

void db_close(DBContext *db) {
    if (!db) return;
    PQfinish(db->conn);
    db->conn = NULL;
    memset(db->bot_user_ids, 0, sizeof(db->bot_user_ids));
}

static bool hash_password(const char *password, char out[256]) {
    const char alphabet[] = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
    unsigned char bytes[16];
    int fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
    if (fd < 0) return false;
    size_t done = 0;
    while (done < sizeof(bytes)) {
        ssize_t n = read(fd, bytes + done, sizeof(bytes) - done);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { close(fd); return false; }
        done += (size_t)n;
    }
    close(fd);
    char salt[21] = "$6$";
    for (int i = 0; i < 16; ++i) salt[3 + i] = alphabet[bytes[i] & 63];
    salt[19] = '$';
    salt[20] = '\0';
    struct crypt_data data = {0};
    const char *hash = crypt_r(password, salt, &data);
    if (!hash || strncmp(hash, "$6$", 3) || strlen(hash) >= 256) return false;
    strcpy(out, hash);
    return true;
}

static bool verify_password(const char *password, const char *hash) {
    if (!password || !hash || strncmp(hash, "$6$", 3)) return false;
    struct crypt_data data = {0};
    const char *actual = crypt_r(password, hash, &data);
    if (!actual || strlen(actual) != strlen(hash)) return false;
    unsigned char diff = 0;
    for (size_t i = 0; hash[i]; ++i) diff |= (unsigned char)(hash[i] ^ actual[i]);
    return diff == 0;
}

ProtocolErrorCode db_create_user(DBContext *db, const char *username, const char *password) {
    if (!protocol_is_valid_username(username) || !protocol_is_valid_password(password))
        return ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT;
    if (protocol_has_bot_prefix(username)) return ERR_USERNAME_TAKEN;
    if (!db_ensure_connected(db)) return ERR_SERVER_ERROR;
    char hash[256];
    if (!hash_password(password, hash)) return ERR_SERVER_ERROR;
    const char *p[] = {username, hash};
    PGresult *r = query(db, "INSERT INTO users(username,password_hash) VALUES($1,$2)", 2, p);
    ProtocolErrorCode code = ERR_SERVER_ERROR;
    if (r && PQresultStatus(r) == PGRES_COMMAND_OK) code = ERR_NONE;
    else if (r) {
        const char *state = PQresultErrorField(r, PG_DIAG_SQLSTATE);
        if (state && !strcmp(state, "23505")) code = ERR_USERNAME_TAKEN;
    }
    PQclear(r);
    return code;
}

ProtocolErrorCode db_verify_login(DBContext *db, const char *username, const char *password,
                                  int *out_user_id, int *out_elo) {
    if (out_user_id) *out_user_id = 0;
    if (out_elo) *out_elo = 0;
    if (!username || !password) return ERR_BAD_CREDENTIALS;
    if (!db_ensure_connected(db)) return ERR_SERVER_ERROR;
    const char *p[] = {username};
    PGresult *r = query(db, "SELECT id,elo,is_bot,password_hash FROM users WHERE username=$1", 1, p);
    ProtocolErrorCode code = ERR_SERVER_ERROR;
    if (r && PQresultStatus(r) == PGRES_TUPLES_OK) {
        code = ERR_BAD_CREDENTIALS;
        if (PQntuples(r) == 1 && !strcmp(PQgetvalue(r, 0, 2), "f") &&
            !PQgetisnull(r, 0, 3) && verify_password(password, PQgetvalue(r, 0, 3))) {
            if (out_user_id) *out_user_id = atoi(PQgetvalue(r, 0, 0));
            if (out_elo) *out_elo = atoi(PQgetvalue(r, 0, 1));
            code = ERR_NONE;
        }
    }
    PQclear(r);
    return code;
}

ProtocolErrorCode db_change_password(DBContext *db, int user_id, const char *old_pass, const char *new_pass) {
    if (!protocol_is_valid_password(new_pass)) return ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT;
    if (!db_ensure_connected(db)) return ERR_SERVER_ERROR;
    char id[24], hash[256];
    snprintf(id, sizeof(id), "%d", user_id);
    const char *p[] = {id};
    PGresult *r = query(db, "SELECT password_hash FROM users WHERE id=$1 AND NOT is_bot", 1, p);
    if (!r || PQresultStatus(r) != PGRES_TUPLES_OK) { PQclear(r); return ERR_SERVER_ERROR; }
    if (PQntuples(r) != 1 || PQgetisnull(r, 0, 0) || !verify_password(old_pass, PQgetvalue(r, 0, 0))) {
        PQclear(r);
        return ERR_WRONG_OLD_PASSWORD;
    }
    /* Compare-and-swap prevents concurrent password changes from overwriting each other. */
    char *old_hash = strdup(PQgetvalue(r, 0, 0));
    PQclear(r);
    if (!old_hash || !hash_password(new_pass, hash)) { free(old_hash); return ERR_SERVER_ERROR; }
    const char *args[] = {id, hash, old_hash};
    r = query(db, "UPDATE users SET password_hash=$2 WHERE id=$1 AND password_hash=$3 AND NOT is_bot", 3, args);
    ProtocolErrorCode code = ERR_SERVER_ERROR;
    if (r && PQresultStatus(r) == PGRES_COMMAND_OK)
        code = !strcmp(PQcmdTuples(r), "1") ? ERR_NONE : ERR_WRONG_OLD_PASSWORD;
    PQclear(r);
    free(old_hash);
    return code;
}

ProtocolErrorCode db_get_profile(DBContext *db, const char *username, ProtocolUserProfile *out) {
    if (!username || !out) return ERR_BAD_ARGUMENTS;
    memset(out, 0, sizeof(*out));
    if (!db_ensure_connected(db)) return ERR_SERVER_ERROR;
    const char *p[] = {username};
    PGresult *r = query(db, "SELECT username,elo,wins,losses,draws,bot_wins,bot_losses,bot_draws FROM users WHERE username=$1", 1, p);
    ProtocolErrorCode code = ERR_SERVER_ERROR;
    if (r && PQresultStatus(r) == PGRES_TUPLES_OK) {
        code = ERR_PLAYER_NOT_FOUND;
        if (PQntuples(r) == 1) {
            snprintf(out->username, sizeof(out->username), "%s", PQgetvalue(r, 0, 0));
            out->elo = atoi(PQgetvalue(r, 0, 1));
            out->wins = atoi(PQgetvalue(r, 0, 2));
            out->losses = atoi(PQgetvalue(r, 0, 3));
            out->draws = atoi(PQgetvalue(r, 0, 4));
            out->bot_wins = atoi(PQgetvalue(r, 0, 5));
            out->bot_losses = atoi(PQgetvalue(r, 0, 6));
            out->bot_draws = atoi(PQgetvalue(r, 0, 7));
            code = ERR_NONE;
        }
    }
    PQclear(r);
    return code;
}

ProtocolErrorCode db_match_create(DBContext *db, int red_id, int yellow_id,
                                  int turn_time, bool is_bot_match, int *out_game_id) {
    if (out_game_id) *out_game_id = 0;
    if (red_id <= 0 || yellow_id <= 0 || red_id == yellow_id || !out_game_id ||
        !protocol_is_valid_turn_time(turn_time)) return ERR_BAD_ARGUMENTS;
    if (!db_ensure_connected(db)) return ERR_SERVER_ERROR;
    char red[24], yellow[24], time[24];
    snprintf(red, sizeof(red), "%d", red_id);
    snprintf(yellow, sizeof(yellow), "%d", yellow_id);
    snprintf(time, sizeof(time), "%d", turn_time);
    const char *p[] = {red, yellow, time, is_bot_match ? "true" : "false"};
    PGresult *r = query(db,
        "INSERT INTO matches(red_id,yellow_id,turn_time,is_bot_match) "
        "SELECT r.id,y.id,$3::integer,$4::boolean FROM users r,users y "
        "WHERE r.id=$1 AND y.id=$2 AND ((NOT $4::boolean AND NOT r.is_bot AND NOT y.is_bot) "
        "OR ($4::boolean AND r.is_bot<>y.is_bot)) RETURNING id", 4, p);
    bool ok = r && PQresultStatus(r) == PGRES_TUPLES_OK && PQntuples(r) == 1;
    if (ok) *out_game_id = atoi(PQgetvalue(r, 0, 0));
    PQclear(r);
    if (!ok) {
        /* Recover for the next request; never replay an ambiguous INSERT. */
        PQreset(db->conn);
        if (PQstatus(db->conn) == CONNECTION_OK) load_bots(db);
    }
    return ok ? ERR_NONE : ERR_SERVER_ERROR;
}

ProtocolErrorCode db_match_finish(DBContext *db, int game_id, int red_id, int yellow_id,
    bool is_bot_match, PieceColor winner, GameOverReason reason, int red_delta, int yellow_delta,
    const int *moves, int move_count) {
    if (game_id <= 0 || red_id <= 0 || yellow_id <= 0 || red_id == yellow_id ||
        winner < PIECE_NONE || winner > PIECE_YELLOW ||
        reason < GAME_OVER_REASON_CONNECT4 || reason > GAME_OVER_REASON_TIMEOUT ||
        move_count < 0 || move_count > 42 || (move_count && !moves)) return ERR_BAD_ARGUMENTS;
    for (int i = 0; i < move_count; ++i)
        if (moves[i] < 0 || moves[i] > 6) return ERR_BAD_ARGUMENTS;
    if (!db_ensure_connected(db)) return ERR_SERVER_ERROR;
    if (is_bot_match) {
        bool red_bot = false, yellow_bot = false;
        for (int i = 1; i <= 3; ++i) {
            red_bot |= red_id == db->bot_user_ids[i];
            yellow_bot |= yellow_id == db->bot_user_ids[i];
        }
        if (red_bot == yellow_bot || (red_bot ? red_delta != 0 : red_delta < 0) ||
            (yellow_bot ? yellow_delta != 0 : yellow_delta < 0)) return ERR_BAD_ARGUMENTS;
    }
    char id[24], red[24], yellow[24], rd[24], yd[24];
    snprintf(id, sizeof(id), "%d", game_id);
    snprintf(red, sizeof(red), "%d", red_id);
    snprintf(yellow, sizeof(yellow), "%d", yellow_id);
    snprintf(rd, sizeof(rd), "%d", red_delta);
    snprintf(yd, sizeof(yd), "%d", yellow_delta);
    const char *p[] = {id, protocol_winner_to_str(winner), protocol_game_over_reason_to_str(reason),
                      rd, yd, red, yellow, is_bot_match ? "true" : "false"};
    if (!command(db, "BEGIN", 0, NULL)) return ERR_SERVER_ERROR;
    PGresult *r = query(db,
        "UPDATE matches SET winner=$2,reason=$3,red_elo_delta=$4,yellow_elo_delta=$5,ended_at=now() "
        "WHERE id=$1 AND red_id=$6 AND yellow_id=$7 AND is_bot_match=$8 AND ended_at IS NULL RETURNING id", 8, p);
    bool ok = r && PQresultStatus(r) == PGRES_TUPLES_OK && PQntuples(r) == 1;
    PQclear(r);
    if (!ok) goto rollback;
    for (int i = 0; i < move_count; ++i) {
        char no[12], col[12];
        snprintf(no, sizeof(no), "%d", i + 1);
        snprintf(col, sizeof(col), "%d", moves[i]);
        const char *mp[] = {id, no, col};
        if (!command(db, "INSERT INTO match_moves(match_id,move_no,col) VALUES($1,$2,$3)", 3, mp)) goto rollback;
    }
    for (int i = 0; i < 2; ++i) {
        bool won = winner == (i == 0 ? PIECE_RED : PIECE_YELLOW);
        const char *up[] = {i == 0 ? red : yellow, i == 0 ? rd : yd,
                            won ? "1" : "0", winner != PIECE_NONE && !won ? "1" : "0",
                            winner == PIECE_NONE ? "1" : "0"};
        const char *sql = is_bot_match
            ? "UPDATE users SET elo=elo+GREATEST($2::integer,0),bot_wins=bot_wins+$3,bot_losses=bot_losses+$4,bot_draws=bot_draws+$5 WHERE id=$1 AND NOT is_bot"
            : "UPDATE users SET elo=elo+$2,wins=wins+$3,losses=losses+$4,draws=draws+$5 WHERE id=$1 AND NOT is_bot";
        if (!command(db, sql, 5, up)) goto rollback;
    }
    if (command(db, "COMMIT", 0, NULL)) return ERR_NONE;
rollback:
    command(db, "ROLLBACK", 0, NULL);
    PQreset(db->conn);
    if (PQstatus(db->conn) == CONNECTION_OK) load_bots(db);
    return ERR_SERVER_ERROR;
}

ProtocolErrorCode db_get_history(DBContext *db, int user_id, const char *mode, int limit,
                                 ProtocolHistoryEntry *out, int *out_count) {
    if (out_count) *out_count = 0;
    if (user_id <= 0 || !out || !out_count || limit < 1 || limit > HISTORY_MAX_LIMIT ||
        (mode && strcmp(mode, "PVP") && strcmp(mode, "BOT"))) return ERR_BAD_ARGUMENTS;
    if (!db_ensure_connected(db)) return ERR_SERVER_ERROR;
    char id[24], lim[12];
    snprintf(id, sizeof(id), "%d", user_id);
    snprintf(lim, sizeof(lim), "%d", limit);
    const char *p[] = {id, mode, lim};
    PGresult *r = query(db,
        "SELECT m.id,u.username,m.winner,(m.red_id=$1),"
        "CASE WHEN m.red_id=$1 THEN m.red_elo_delta ELSE m.yellow_elo_delta END,"
        "floor(extract(epoch FROM m.ended_at))::bigint FROM matches m JOIN users u ON "
        "u.id=CASE WHEN m.red_id=$1 THEN m.yellow_id ELSE m.red_id END "
        "WHERE (m.red_id=$1 OR m.yellow_id=$1) AND m.ended_at IS NOT NULL "
        "AND ($2::text IS NULL OR m.is_bot_match=($2='BOT')) "
        "ORDER BY m.ended_at DESC,m.id DESC LIMIT $3", 3, p);
    if (!r || PQresultStatus(r) != PGRES_TUPLES_OK) { PQclear(r); return ERR_SERVER_ERROR; }
    int count = PQntuples(r);
    for (int i = 0; i < count; ++i) {
        memset(&out[i], 0, sizeof(out[i]));
        out[i].game_id = atoi(PQgetvalue(r, i, 0));
        snprintf(out[i].opponent, sizeof(out[i].opponent), "%s", PQgetvalue(r, i, 1));
        PieceColor winner = protocol_winner_from_str(PQgetvalue(r, i, 2));
        PieceColor own = !strcmp(PQgetvalue(r, i, 3), "t") ? PIECE_RED : PIECE_YELLOW;
        out[i].result = winner == PIECE_NONE ? GAME_RESULT_DRAW : winner == own ? GAME_RESULT_WIN : GAME_RESULT_LOSS;
        out[i].elo_delta = atoi(PQgetvalue(r, i, 4));
        out[i].timestamp = strtoll(PQgetvalue(r, i, 5), NULL, 10);
    }
    *out_count = count;
    PQclear(r);
    return ERR_NONE;
}

ProtocolErrorCode db_get_game(DBContext *db, int game_id, char *out_red, char *out_yellow,
                              PieceColor *out_winner, int *out_moves, int *out_move_count) {
    if (out_move_count) *out_move_count = 0;
    if (!out_red || !out_yellow || !out_winner || !out_moves || !out_move_count) return ERR_BAD_ARGUMENTS;
    if (!db_ensure_connected(db)) return ERR_SERVER_ERROR;
    char id[24];
    snprintf(id, sizeof(id), "%d", game_id);
    const char *p[] = {id};
    /* One snapshot for metadata and moves; completed matches are immutable. */
    PGresult *r = query(db,
        "SELECT r.username,y.username,m.winner,mm.col FROM matches m "
        "JOIN users r ON r.id=m.red_id JOIN users y ON y.id=m.yellow_id "
        "LEFT JOIN match_moves mm ON mm.match_id=m.id "
        "WHERE m.id=$1 AND m.ended_at IS NOT NULL ORDER BY mm.move_no", 1, p);
    if (!r || PQresultStatus(r) != PGRES_TUPLES_OK) { PQclear(r); return ERR_SERVER_ERROR; }
    if (!PQntuples(r)) { PQclear(r); return ERR_GAME_NOT_FOUND; }
    if (PQntuples(r) > 42) { PQclear(r); return ERR_SERVER_ERROR; }
    snprintf(out_red, USERNAME_MAX_LEN + 1, "%s", PQgetvalue(r, 0, 0));
    snprintf(out_yellow, USERNAME_MAX_LEN + 1, "%s", PQgetvalue(r, 0, 1));
    *out_winner = protocol_winner_from_str(PQgetvalue(r, 0, 2));
    for (int i = 0; i < PQntuples(r); ++i)
        if (!PQgetisnull(r, i, 3)) out_moves[(*out_move_count)++] = atoi(PQgetvalue(r, i, 3));
    PQclear(r);
    return ERR_NONE;
}
