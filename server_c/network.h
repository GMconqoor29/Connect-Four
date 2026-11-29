/**
 * @file network.h
 * @brief Non-blocking TCP socket, poll() multiplexing, NDJSON 4096B framing,
 *        POLLOUT write buffer, and deferred socket closure (Owner: A).
 */

#ifndef NETWORK_H
#define NETWORK_H

#include "protocol.h"
#include <cjson/cJSON.h>

#ifdef __cplusplus
extern "C" {
#endif

#define MAX_CLIENTS         256
#define MAX_ROOMS           64
#define MAX_ACTIVE_MATCHES  128
#define SEND_BUF_INIT_CAP   16384
#define SEND_BUF_MAX_CAP    131072

typedef struct ClientConn {
    int fd;
    bool active;
    char recv_buf[PROTOCOL_RECV_BUF_SIZE];
    size_t recv_len;
    bool discarding_oversized;
    char *send_buf;
    size_t send_len;
    size_t send_cap;
    bool close_after_flush;
    bool closing;
    int64_t last_active_time;
    void *user_data; /* Points to ClientSession * */
} ClientConn;

int64_t monotonic_sec(void);
bool network_init(uint16_t port);
uint16_t network_get_bound_port(void);
void network_poll_once(int timeout_ms);
void network_reap_closing(void);
void network_shutdown(void);

ClientConn *network_get_conn(int index);

bool network_send_line(ClientConn *conn, const char *json_str);
bool network_send_json(ClientConn *conn, const cJSON *obj);

/**
 * STRICT OWNERSHIP RULE (TAKES OWNERSHIP):
 * network_send_ok ALWAYS takes ownership of extra_fields (which may be NULL)
 * and frees it with cJSON_Delete() on EVERY exit path, including failures.
 * Callers MUST NOT call cJSON_Delete(extra_fields) after passing it in.
 */
bool network_send_ok(ClientConn *conn, int64_t cmd_id, const char *cmd, cJSON *extra_fields);

bool network_send_err(ClientConn *conn, int64_t cmd_id, bool has_id, ProtocolErrorCode code);
void network_request_close(ClientConn *conn);

#ifdef __cplusplus
}
#endif

#endif /* NETWORK_H */
