/**
 * @file lobby.h
 * @brief ClientSession state machine, NDJSON pre-dispatch guard, auth, rooms,
 *        challenges, ELO matchmaking, and presence routing (Owner: A).
 */

#ifndef LOBBY_H
#define LOBBY_H

#include "protocol.h"
#include "network.h"

#if defined(__has_include) && __has_include("database.h")
#include "database.h"
#define HAVE_DATABASE_H 1
#else
#define HAVE_DATABASE_H 0
#ifdef __cplusplus
extern "C" {
#endif
typedef struct pg_conn PGconn;
typedef struct {
    PGconn *conn;
    int bot_user_ids[4];
} DBContext;

bool db_load_env(const char *path);
bool db_connect(DBContext *db);
bool db_ensure_connected(DBContext *db);
void db_cleanup_incomplete_matches(DBContext *db);
void db_close(DBContext *db);

ProtocolErrorCode db_create_user(DBContext *db, const char *username, const char *password);
ProtocolErrorCode db_verify_login(DBContext *db, const char *username, const char *password,
                                  int *out_user_id, int *out_elo);
ProtocolErrorCode db_change_password(DBContext *db, int user_id, const char *old_pass, const char *new_pass);
ProtocolErrorCode db_get_profile(DBContext *db, const char *username, ProtocolUserProfile *out_profile);
ProtocolErrorCode db_get_history(DBContext *db, int user_id, const char *mode_filter, int limit,
                                 ProtocolHistoryEntry *out_entries, int *out_count);
ProtocolErrorCode db_get_game(DBContext *db, int game_id,
                              char *out_red, char *out_yellow,
                              PieceColor *out_winner, int *out_moves, int *out_move_count);
#ifdef __cplusplus
}
#endif
#endif

#ifdef __cplusplus
extern "C" {
#endif

typedef struct ClientSession {
    ClientConn *conn;
    bool active;
    int user_id;
    char username[USERNAME_MAX_LEN + 1];
    int elo;
    ClientState state;
    int current_room_id;
    int current_match_index;
    ProtocolLobbyState lobby_state;
    ProtocolRematchState rematch;
} ClientSession;

void lobby_init(DBContext *db);
void lobby_on_connect(ClientConn *conn, int64_t now);
void lobby_on_line(ClientConn *conn, const char *line, int64_t now);
void lobby_on_disconnect(ClientConn *conn);
void lobby_tick(int64_t now);

ClientSession *lobby_find_session_by_username(const char *username);
void lobby_on_match_started(ClientSession *red, ClientSession *yellow,
                            int match_index, int room_id);
void lobby_on_match_ended(ClientSession *red, const char *red_name,
                          ClientSession *yellow, const char *yellow_name,
                          int room_id, int turn_time_sec);
void lobby_broadcast_status_change(const char *username, PlayerStatus status);

#ifdef __cplusplus
}
#endif

#endif /* LOBBY_H */
