/** Real PostgreSQL tests. Uses a unique schema; never deletes application data. */
#include "database.h"
#include <libpq-fe.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static DBContext db;
static void sql(const char *text) {
    PGresult *r = PQexec(db.conn, text);
    if (PQresultStatus(r) != PGRES_COMMAND_OK && PQresultStatus(r) != PGRES_TUPLES_OK)
        fprintf(stderr, "Test SQL failed: %s\n", PQresultErrorMessage(r));
    assert(PQresultStatus(r) == PGRES_COMMAND_OK || PQresultStatus(r) == PGRES_TUPLES_OK);
    PQclear(r);
}
static int scalar(const char *text) {
    PGresult *r = PQexec(db.conn, text);
    assert(PQresultStatus(r) == PGRES_TUPLES_OK && PQntuples(r) == 1);
    int value = atoi(PQgetvalue(r, 0, 0));
    PQclear(r);
    return value;
}
static void load_schema(void) {
    FILE *f = fopen("../database/schema.sql", "rb");
    assert(f);
    assert(fseek(f, 0, SEEK_END) == 0);
    long n = ftell(f);
    assert(n > 0 && fseek(f, 0, SEEK_SET) == 0);
    char *buf = calloc((size_t)n + 1, 1);
    assert(buf && fread(buf, 1, (size_t)n, f) == (size_t)n);
    fclose(f);
    sql(buf);
    free(buf);
}
static int create_match(int red, int yellow, bool bot) {
    int game = 0;
    assert(db_match_create(&db, red, yellow, 30, bot, &game) == ERR_NONE && game > 0);
    return game;
}
static void profile(const char *user, int elo, int w, int l, int d, int bw, int bl, int bd) {
    ProtocolUserProfile p;
    assert(db_get_profile(&db, user, &p) == ERR_NONE);
    assert(p.elo == elo && p.wins == w && p.losses == l && p.draws == d);
    assert(p.bot_wins == bw && p.bot_losses == bl && p.bot_draws == bd);
}
int main(void) {
    /* Config parsing does not execute shell syntax and preserves process overrides. */
    char file[] = "/tmp/connect4-env-XXXXXX";
    int fd = mkstemp(file);
    assert(fd >= 0);
    FILE *f = fdopen(fd, "w");
    assert(f);
    fputs("# comment\n PGPORT = '5432' \nPGPASSWORD=\"literal$()#value\"\n", f);
    fclose(f);
    char *saved_port = getenv("PGPORT") ? strdup(getenv("PGPORT")) : NULL;
    char *saved_pass = getenv("PGPASSWORD") ? strdup(getenv("PGPASSWORD")) : NULL;
    setenv("PGPORT", "5432", 1);
    unsetenv("PGPASSWORD");
    assert(db_load_env(file));
    assert(!strcmp(getenv("PGPORT"), "5432"));
    assert(!strcmp(getenv("PGPASSWORD"), "literal$()#value"));
    if (saved_port) setenv("PGPORT", saved_port, 1); else unsetenv("PGPORT");
    if (saved_pass) setenv("PGPASSWORD", saved_pass, 1); else unsetenv("PGPASSWORD");
    free(saved_port); free(saved_pass);
    unlink(file);
    assert(!db_load_env("/does-not-exist/connect4.env"));

    /* Bootstrap without db_connect: the new schema has not been seeded yet. */
    db.conn = PQconnectdb("");
    assert(PQstatus(db.conn) == CONNECTION_OK);
    char schema[64], statement[256];
    snprintf(schema, sizeof(schema), "connect4_test_%ld", (long)getpid());
    snprintf(statement, sizeof(statement), "CREATE SCHEMA %s; SET search_path TO %s", schema, schema);
    sql(statement);
    load_schema();
    load_schema(); /* schema must remain idempotent */
    snprintf(statement, sizeof(statement), "-c search_path=%s", schema);
    char *saved_options = getenv("PGOPTIONS") ? strdup(getenv("PGOPTIONS")) : NULL;
    setenv("PGOPTIONS", statement, 1);
    db_close(&db);
    assert(db_connect(&db));
    for (int i = 1; i <= 3; ++i) assert(db.bot_user_ids[i] > 0);

    assert(db_create_user(&db, "alice", "secret1") == ERR_NONE);
    assert(db_create_user(&db, "bob", "secret1") == ERR_NONE);
    assert(db_create_user(&db, "alice", "secret1") == ERR_USERNAME_TAKEN);
    assert(db_create_user(&db, "bot_reserved", "secret1") == ERR_USERNAME_TAKEN);
    assert(db_create_user(&db, "a';--", "secret1") == ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT);
    assert(db_create_user(&db, "valid", "short") == ERR_INVALID_USERNAME_OR_PASSWORD_FORMAT);
    assert(scalar("SELECT count(*) FROM users WHERE password_hash LIKE '$6$%' AND NOT is_bot") == 2);
    assert(scalar("SELECT count(DISTINCT password_hash) FROM users WHERE NOT is_bot") == 2);
    assert(scalar("SELECT length(split_part(password_hash,'$',3)) FROM users WHERE username='alice'") == 16);
    int alice, bob, elo;
    assert(db_verify_login(&db, "alice", "secret1", &alice, &elo) == ERR_NONE && elo == 1200);
    assert(db_verify_login(&db, "bob", "secret1", &bob, &elo) == ERR_NONE);
    assert(db_verify_login(&db, "alice", "badpass", NULL, NULL) == ERR_BAD_CREDENTIALS);
    assert(db_verify_login(&db, "' OR true--", "secret1", NULL, NULL) == ERR_BAD_CREDENTIALS);
    const char *bots[] = {"BOT_EASY", "BOT_MEDIUM", "BOT_HARD"};
    for (int i = 0; i < 3; ++i)
        assert(db_verify_login(&db, bots[i], "secret1", NULL, NULL) == ERR_BAD_CREDENTIALS);
    assert(db_change_password(&db, alice, "wrongpw", "newpass") == ERR_WRONG_OLD_PASSWORD);
    assert(db_change_password(&db, alice, "secret1", "newpass") == ERR_NONE);
    assert(db_verify_login(&db, "alice", "secret1", NULL, NULL) == ERR_BAD_CREDENTIALS);
    assert(db_verify_login(&db, "alice", "newpass", NULL, NULL) == ERR_NONE);
    ProtocolUserProfile p;
    assert(db_get_profile(&db, "missing", &p) == ERR_PLAYER_NOT_FOUND);

    int moves[] = {0,1,0,1,0,1,0}, replay[42], count;
    char red[17], yellow[17];
    PieceColor winner;
    int game = create_match(alice, bob, false);
    assert(db_get_game(&db, game, red, yellow, &winner, replay, &count) == ERR_GAME_NOT_FOUND);
    ProtocolHistoryEntry h[HISTORY_MAX_LIMIT];
    assert(db_get_history(&db, alice, NULL, 30, h, &count) == ERR_NONE && count == 0);
    assert(db_match_finish(&db, game, alice, bob, false, PIECE_RED,
        GAME_OVER_REASON_CONNECT4, 16, -16, moves, 7) == ERR_NONE);
    profile("alice", 1216, 1,0,0, 0,0,0);
    profile("bob", 1184, 0,1,0, 0,0,0);
    assert(db_get_game(&db, game, red, yellow, &winner, replay, &count) == ERR_NONE);
    assert(!strcmp(red, "alice") && !strcmp(yellow, "bob") && winner == PIECE_RED && count == 7);
    assert(!memcmp(moves, replay, sizeof(moves)));
    assert(db_match_finish(&db, game, alice, bob, false, PIECE_RED,
        GAME_OVER_REASON_CONNECT4, 16, -16, moves, 7) == ERR_SERVER_ERROR);
    profile("alice", 1216, 1,0,0, 0,0,0); /* cannot finish twice */
    assert(db_get_history(&db, bob, "PVP", 30, h, &count) == ERR_NONE && count == 1);
    assert(h[0].result == GAME_RESULT_LOSS && h[0].elo_delta == -16 && h[0].timestamp > 0);

    /* Trigger a SQL failure after the match update and first six inserted moves. */
    int failed = create_match(alice, bob, false);
    sql("CREATE FUNCTION reject_move() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF NEW.move_no=7 THEN RAISE EXCEPTION 'injected move failure'; END IF; RETURN NEW; END $$");
    sql("CREATE TRIGGER fail_seventh BEFORE INSERT ON match_moves FOR EACH ROW EXECUTE FUNCTION reject_move()");
    assert(db_match_finish(&db, failed, alice, bob, false, PIECE_RED,
        GAME_OVER_REASON_CONNECT4, 16, -16, moves, 7) == ERR_SERVER_ERROR);
    assert(scalar("SELECT count(*) FROM matches WHERE ended_at IS NOT NULL") == 1);
    assert(scalar("SELECT count(*) FROM match_moves") == 7);
    profile("alice", 1216, 1,0,0, 0,0,0);
    sql("DROP TRIGGER fail_seventh ON match_moves");
    /* Also fail the second user's update: the first user's stats must roll back. */
    sql("CREATE FUNCTION reject_stats() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF NEW.username='bob' THEN RAISE EXCEPTION 'injected stats failure'; END IF; RETURN NEW; END $$");
    sql("CREATE TRIGGER fail_stats BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION reject_stats()");
    assert(db_match_finish(&db, failed, alice, bob, false, PIECE_RED,
        GAME_OVER_REASON_CONNECT4, 16,-16, moves,7) == ERR_SERVER_ERROR);
    profile("alice", 1216, 1,0,0, 0,0,0);
    assert(scalar("SELECT count(*) FROM match_moves") == 7);
    assert(scalar("SELECT count(*) FROM matches WHERE ended_at IS NOT NULL") == 1);
    sql("DROP TRIGGER fail_stats ON users");
    assert(db_match_finish(&db, failed, alice, bob, false, PIECE_NONE,
        GAME_OVER_REASON_DRAW_AGREED, 0,0, NULL,0) == ERR_NONE);
    assert(db_get_game(&db, failed, red, yellow, &winner, replay, &count) == ERR_NONE && count == 0);
    profile("alice", 1216, 1,0,1, 0,0,0);

    int bot = db.bot_user_ids[1];
    game = create_match(alice, bot, true);
    assert(db_match_finish(&db, game, alice, bot, true, PIECE_YELLOW,
        GAME_OVER_REASON_RESIGN, -3,3, NULL,0) == ERR_BAD_ARGUMENTS);
    assert(db_match_finish(&db, game, alice, bot, true, PIECE_RED,
        GAME_OVER_REASON_RESIGN, 3,0, NULL,0) == ERR_NONE);
    game = create_match(bot, alice, true);
    assert(db_match_finish(&db, game, bot, alice, true, PIECE_RED,
        GAME_OVER_REASON_TIMEOUT, 0,0, NULL,0) == ERR_NONE);
    game = create_match(bot, alice, true);
    assert(db_match_finish(&db, game, bot, alice, true, PIECE_NONE,
        GAME_OVER_REASON_DRAW_AGREED, 0,0, NULL,0) == ERR_NONE);
    profile("alice", 1219, 1,0,1, 1,1,1);
    profile("BOT_EASY", 800, 0,0,0, 0,0,0);
    assert(db_get_history(&db, alice, "BOT", 30, h, &count) == ERR_NONE && count == 3);
    assert(h[0].result == GAME_RESULT_DRAW && !strcmp(h[0].opponent, "BOT_EASY"));
    assert(db_get_history(&db, alice, "PVP", 30, h, &count) == ERR_NONE && count == 2);
    assert(db_get_history(&db, alice, NULL, 1, h, &count) == ERR_NONE && count == 1);
    assert(db_get_history(&db, alice, "INVALID", 30, h, &count) == ERR_BAD_ARGUMENTS);
    assert(db_get_history(&db, alice, NULL, 31, h, &count) == ERR_BAD_ARGUMENTS);
    assert(db_get_game(&db, 2147483647, red, yellow, &winner, replay, &count) == ERR_GAME_NOT_FOUND);

    /* Force a broken backend, observe failure, then recover using PQreset. */
    int old_pid = PQbackendPID(db.conn);
    PGconn *admin = PQconnectdb("");
    assert(PQstatus(admin) == CONNECTION_OK);
    snprintf(statement, sizeof(statement), "SELECT pg_terminate_backend(%d)", old_pid);
    PGresult *r = PQexec(admin, statement);
    assert(PQresultStatus(r) == PGRES_TUPLES_OK);
    PQclear(r); PQfinish(admin);
    r = PQexec(db.conn, "SELECT 1"); PQclear(r);
    assert(db_ensure_connected(&db) && PQbackendPID(db.conn) != old_pid);
    assert(db_verify_login(&db, "alice", "newpass", NULL, NULL) == ERR_NONE);
    db_close(&db);
    assert(db_connect(&db)); /* credentials and matches persist across reconnect */
    profile("alice", 1219, 1,0,1, 1,1,1);
    game = create_match(alice, bob, false);
    snprintf(statement, sizeof(statement), "INSERT INTO match_moves VALUES(%d,1,3)", game);
    sql(statement);
    db_cleanup_incomplete_matches(&db);
    assert(scalar("SELECT count(*) FROM matches WHERE ended_at IS NULL") == 0);
    assert(scalar("SELECT count(*) FROM matches") == 5);
    assert(scalar("SELECT count(*) FROM match_moves") == 7);
    /* Exercise the actual server dispatch and persistence over TCP as well. */
    setenv("PGUSER", PQuser(db.conn), 1);
    setenv("PGDATABASE", PQdb(db.conn), 1);
    setenv("PGHOST", PQhost(db.conn), 1);
    setenv("PGPORT", PQport(db.conn), 1);
    assert(system("python3 tests/integration_database_wire.py") == 0);
    assert(system("python3 tests/integration_match_wire.py") == 0);
    snprintf(statement, sizeof(statement), "DROP SCHEMA %s CASCADE", schema);
    sql(statement);
    db_close(&db);
    if (saved_options) setenv("PGOPTIONS", saved_options, 1); else unsetenv("PGOPTIONS");
    free(saved_options);
    puts("database: PASS (auth, salt, SQL injection, persistence, replay/history, transactions, Bot stats, reconnect, cleanup)");
    return 0;
}
