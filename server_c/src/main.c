/**
 * @file main.c
 * @brief Connect Four Online server entry point & single-threaded poll() event loop (Owner: A).
 */

#include "protocol.h"
#include "network.h"
#include "lobby.h"

#if defined(__has_include) && __has_include("match.h")
#include "match.h"
#else
void match_init_all(DBContext *db);
void match_tick_timers(int64_t now);
#endif

#include <signal.h>
#include <stdio.h>
#include <stdlib.h>

static volatile sig_atomic_t g_running = 1;

static void handle_stop_signal(int sig) {
    (void)sig;
    g_running = 0;
}

int main(int argc, char **argv) {
    uint16_t port = PROTOCOL_DEFAULT_PORT;
    const char *env_port = getenv("CONNECT4_PORT");
    if (env_port && env_port[0] != '\0') {
        long p = strtol(env_port, NULL, 10);
        if (p > 0 && p <= 65535) {
            port = (uint16_t)p;
        }
    }
    if (argc >= 2) {
        long p = strtol(argv[1], NULL, 10);
        if (p > 0 && p <= 65535) {
            port = (uint16_t)p;
        }
    }

    signal(SIGPIPE, SIG_IGN);

    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = handle_stop_signal;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);

    DBContext db;
    memset(&db, 0, sizeof(db));
    /* Accept both repository-root and server_c working directories. */
    if (!db_load_env("database/db_config.env"))
        db_load_env("../database/db_config.env");
    if (!db_connect(&db)) {
        fprintf(stderr, "[server] Warning: DB connection unavailable at startup; continuing.\n");
    } else {
        db_cleanup_incomplete_matches(&db);
    }

    if (!network_init(port)) {
        fprintf(stderr, "[server] Failed to initialize TCP listener on port %u.\n",
                (unsigned)port);
        db_close(&db);
        return 1;
    }

    lobby_init(&db);
    match_init_all(&db);

    printf("[server] Connect Four Online (Protocol v%s) listening on port %u...\n",
           PROTOCOL_VERSION, (unsigned)network_get_bound_port());
    fflush(stdout);

    while (g_running) {
        network_poll_once(250);
        int64_t now = monotonic_sec();
        lobby_tick(now);
        match_tick_timers(now);
        network_reap_closing();
    }

    printf("\n[server] Shutting down cleanly...\n");
    network_shutdown();
    db_close(&db);
    return 0;
}
