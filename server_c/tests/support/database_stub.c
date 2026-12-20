/* Test fixture only. Never link into connect4_server. */
#include "database.h"
#include <crypt.h>
#include <fcntl.h>
#include <stdio.h>
#include <unistd.h>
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

bool db_load_env(const char *path) { (void)path; return true; }
bool db_connect(DBContext *db) {
    memset(g_stub_users, 0, sizeof(g_stub_users));
    g_stub_next_uid = 1;
    stub_seed_bots(db);
    return true;
}
bool db_ensure_connected(DBContext *db) { (void)db; return true; }
void db_cleanup_incomplete_matches(DBContext *db) { (void)db; }
void db_close(DBContext *db) { (void)db; }

ProtocolErrorCode db_create_user(DBContext *db, const char *username, const char *password) {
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

ProtocolErrorCode db_verify_login(DBContext *db, const char *username, const char *password,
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

ProtocolErrorCode db_change_password(DBContext *db, int user_id,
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

ProtocolErrorCode db_get_profile(DBContext *db, const char *username,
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

ProtocolErrorCode db_get_history(DBContext *db, int user_id, const char *mode_filter,
                                                int limit, ProtocolHistoryEntry *out_entries,
                                                int *out_count) {
    (void)db; (void)user_id; (void)mode_filter; (void)limit; (void)out_entries;
    if (out_count) *out_count = 0;
    return ERR_NONE;
}

ProtocolErrorCode db_get_game(DBContext *db, int game_id,
                                             char *out_red, char *out_yellow,
                                             PieceColor *out_winner, int *out_moves,
                                             int *out_move_count) {
    (void)db; (void)game_id; (void)out_red; (void)out_yellow;
    (void)out_winner; (void)out_moves; (void)out_move_count;
    return ERR_GAME_NOT_FOUND;
}

