/** Phase 2 module contract. Owner: B - Nguyen Duc Hoang. See PLAN.md section 3.2. */
#ifndef DATABASE_H
#define DATABASE_H

#include "protocol.h"

typedef struct pg_conn PGconn; /* forward declare để không bắt mọi file include libpq-fe.h */

typedef struct {
    PGconn *conn;
    int bot_user_ids[4]; /* index theo BotDifficulty: 1=EASY, 2=MEDIUM, 3=HARD */
} DBContext;

/* Zero-initialize DBContext before first use; close before discarding it.
 * db_load_env reads PG* settings without overriding the process environment.
 * All functions run synchronously on the server event-loop thread.
 */

bool db_load_env(const char *path);
bool db_connect(DBContext *db);
bool db_ensure_connected(DBContext *db); /* kiểm tra CONNECTION_OK, nếu đứt gọi PQreset */
void db_cleanup_incomplete_matches(DBContext *db); /* gọi lúc startup: DELETE FROM matches WHERE ended_at IS NULL */
void db_close(DBContext *db);

/* Auth & Account */
ProtocolErrorCode db_create_user(DBContext *db, const char *username, const char *password);
ProtocolErrorCode db_verify_login(DBContext *db, const char *username, const char *password,
                                  int *out_user_id, int *out_elo);
ProtocolErrorCode db_change_password(DBContext *db, int user_id, const char *old_pass, const char *new_pass);
ProtocolErrorCode db_get_profile(DBContext *db, const char *username, ProtocolUserProfile *out_profile);

/* Match & Replay */
ProtocolErrorCode db_match_create(DBContext *db, int red_id, int yellow_id,
                                  int turn_time, bool is_bot_match, int *out_game_id);
ProtocolErrorCode db_match_finish(DBContext *db, int game_id,
                                  int red_id, int yellow_id, bool is_bot_match,
                                  PieceColor winner_piece, GameOverReason reason,
                                  int red_elo_delta, int yellow_elo_delta,
                                  const int *moves, int move_count);
ProtocolErrorCode db_get_history(DBContext *db, int user_id, const char *mode_filter, int limit,
                                 ProtocolHistoryEntry *out_entries, int *out_count);
/* Caller supplies username buffers of USERNAME_MAX_LEN+1 and 42 move slots.
 * History caller supplies at least limit entries (1..HISTORY_MAX_LIMIT).
 */
ProtocolErrorCode db_get_game(DBContext *db, int game_id,
                              char *out_red, char *out_yellow,
                              PieceColor *out_winner, int *out_moves, int *out_move_count);

#endif
