/**
 * @file network.c
 * @brief Non-blocking TCP socket, poll() multiplexing, NDJSON 4096B framing,
 *        POLLOUT write buffer, and deferred socket closure (Owner: A).
 */

#include "network.h"
#include "lobby.h"

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

static int g_listen_fd = -1;
static uint16_t g_bound_port = 0;
static ClientConn g_conns[MAX_CLIENTS];

static bool network_trace_enabled(void) {
    static int cached = -1;
    if (cached < 0) {
        const char *v = getenv("CONNECT4_TRACE");
        cached = (v && v[0] != '\0' && strcmp(v, "0") != 0) ? 1 : 0;
    }
    return cached != 0;
}

static void network_trace_log(const char *dir, const ClientConn *conn, const char *line) {
    if (!network_trace_enabled() || !conn || !line) {
        return;
    }
    const ClientSession *s = (const ClientSession *)conn->user_data;
    if (s && s->active && s->username[0] != '\0') {
        fprintf(stdout, "[%s fd=%d %-8s] %s\n", dir, conn->fd, s->username, line);
    } else {
        fprintf(stdout, "[%s fd=%d %-8s] %s\n", dir, conn->fd, "-", line);
    }
    fflush(stdout);
}

int64_t monotonic_sec(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        return (int64_t)time(NULL);
    }
    return (int64_t)ts.tv_sec;
}

static bool set_nonblocking(int fd) {
    int flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0) return false;
    return (fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0);
}

static void reset_conn_slot(ClientConn *conn) {
    if (!conn) return;
    memset(conn, 0, sizeof(*conn));
    conn->fd = -1;
}

bool network_init(uint16_t port) {
    if (g_listen_fd >= 0) {
        network_shutdown();
    }
    for (int i = 0; i < MAX_CLIENTS; ++i) {
        reset_conn_slot(&g_conns[i]);
    }

    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) {
        perror("socket");
        return false;
    }

    int opt = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    if (!set_nonblocking(fd)) {
        perror("fcntl(O_NONBLOCK)");
        close(fd);
        return false;
    }

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port = htons(port);

    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        perror("bind");
        close(fd);
        return false;
    }

    if (listen(fd, 128) < 0) {
        perror("listen");
        close(fd);
        return false;
    }

    struct sockaddr_in bound;
    socklen_t blen = sizeof(bound);
    if (getsockname(fd, (struct sockaddr *)&bound, &blen) == 0) {
        g_bound_port = ntohs(bound.sin_port);
    } else {
        g_bound_port = port;
    }

    g_listen_fd = fd;
    return true;
}

uint16_t network_get_bound_port(void) {
    return g_bound_port;
}

ClientConn *network_get_conn(int index) {
    if (index < 0 || index >= MAX_CLIENTS) return NULL;
    return &g_conns[index];
}

static bool flush_send_buf(ClientConn *conn) {
    if (!conn || !conn->active || conn->closing || conn->fd < 0) {
        return false;
    }
    while (conn->send_len > 0) {
        ssize_t n = send(conn->fd, conn->send_buf, conn->send_len, MSG_NOSIGNAL);
        if (n > 0) {
            size_t sent = (size_t)n;
            if (sent < conn->send_len) {
                memmove(conn->send_buf, conn->send_buf + sent, conn->send_len - sent);
            }
            conn->send_len -= sent;
        } else if (n < 0 && errno == EINTR) {
            continue;
        } else if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            break;
        } else {
            conn->closing = true;
            return false;
        }
    }

    if (conn->send_len == 0 && conn->close_after_flush) {
        conn->closing = true;
    }
    return true;
}

bool network_send_line(ClientConn *conn, const char *json_str) {
    if (!conn || !conn->active || conn->closing || conn->close_after_flush || !json_str) {
        return false;
    }

    size_t len = strlen(json_str);
    size_t needed = conn->send_len + len + 1; /* + '\n' */
    if (needed > SEND_BUF_MAX_CAP) {
        conn->closing = true;
        return false;
    }

    if (needed > conn->send_cap) {
        size_t new_cap = conn->send_cap > 0 ? conn->send_cap : SEND_BUF_INIT_CAP;
        while (new_cap < needed) {
            if (new_cap >= SEND_BUF_MAX_CAP) {
                new_cap = SEND_BUF_MAX_CAP;
                break;
            }
            new_cap *= 2;
        }
        if (new_cap < needed) {
            conn->closing = true;
            return false;
        }
        char *nbuf = (char *)realloc(conn->send_buf, new_cap);
        if (!nbuf) {
            conn->closing = true;
            return false;
        }
        conn->send_buf = nbuf;
        conn->send_cap = new_cap;
    }

    memcpy(conn->send_buf + conn->send_len, json_str, len);
    conn->send_buf[conn->send_len + len] = '\n';
    conn->send_len += len + 1;

    network_trace_log("S->C", conn, json_str);

    return flush_send_buf(conn);
}

bool network_send_json(ClientConn *conn, const cJSON *obj) {
    if (!conn || !obj) return false;
    char *printed = cJSON_PrintUnformatted(obj);
    if (!printed) return false;
    bool ok = network_send_line(conn, printed);
    cJSON_free(printed);
    return ok;
}

bool network_send_ok(ClientConn *conn, int64_t cmd_id, const char *cmd, cJSON *extra_fields) {
    if (!conn || !cmd) {
        cJSON_Delete(extra_fields);
        return false;
    }

    cJSON *root = cJSON_CreateObject();
    if (!root) {
        cJSON_Delete(extra_fields);
        return false;
    }

    cJSON_AddStringToObject(root, KEY_TYPE, MSG_TYPE_OK);
    cJSON_AddNumberToObject(root, KEY_ID, (double)cmd_id);
    cJSON_AddStringToObject(root, KEY_CMD, cmd);

    if (extra_fields && cJSON_IsObject(extra_fields)) {
        for (cJSON *child = extra_fields->child; child != NULL; child = child->next) {
            if (child->string) {
                cJSON *dup = cJSON_Duplicate(child, true);
                if (dup) {
                    cJSON_AddItemToObject(root, child->string, dup);
                }
            }
        }
    }

    /* Strict takes-ownership: always delete extra_fields */
    cJSON_Delete(extra_fields);

    bool ok = network_send_json(conn, root);
    cJSON_Delete(root);
    return ok;
}

bool network_send_err(ClientConn *conn, int64_t cmd_id, bool has_id, ProtocolErrorCode code) {
    if (!conn || !conn->active || conn->closing) return false;

    cJSON *root = cJSON_CreateObject();
    if (!root) return false;

    cJSON_AddStringToObject(root, KEY_TYPE, MSG_TYPE_ERR);
    if (has_id) {
        cJSON_AddNumberToObject(root, KEY_ID, (double)cmd_id);
    } else {
        cJSON_AddNullToObject(root, KEY_ID);
    }
    cJSON_AddNumberToObject(root, KEY_CODE, (double)code);
    cJSON_AddStringToObject(root, KEY_REASON, protocol_error_code_to_reason(code));

    bool ok = network_send_json(conn, root);
    cJSON_Delete(root);
    return ok;
}

void network_request_close(ClientConn *conn) {
    if (!conn || !conn->active) return;
    if (conn->send_len == 0) {
        conn->closing = true;
    } else {
        conn->close_after_flush = true;
    }
}

static void handle_accept(int64_t now) {
    while (1) {
        struct sockaddr_in cli_addr;
        socklen_t cli_len = sizeof(cli_addr);
        int cfd = accept(g_listen_fd, (struct sockaddr *)&cli_addr, &cli_len);
        if (cfd < 0) {
            if (errno == EINTR) continue;
            if (errno == EAGAIN || errno == EWOULDBLOCK) break;
            perror("accept");
            break;
        }

        if (!set_nonblocking(cfd)) {
            close(cfd);
            continue;
        }

        int free_slot = -1;
        for (int i = 0; i < MAX_CLIENTS; ++i) {
            if (!g_conns[i].active) {
                free_slot = i;
                break;
            }
        }

        if (free_slot < 0) {
            close(cfd);
            continue;
        }

        ClientConn *conn = &g_conns[free_slot];
        reset_conn_slot(conn);
        conn->send_buf = (char *)malloc(SEND_BUF_INIT_CAP);
        if (!conn->send_buf) {
            close(cfd);
            continue;
        }
        conn->fd = cfd;
        conn->active = true;
        conn->send_cap = SEND_BUF_INIT_CAP;
        conn->last_active_time = now;

        lobby_on_connect(conn, now);
    }
}

static void process_incoming_bytes(ClientConn *conn, const char *data, size_t len, int64_t now) {
    size_t offset = 0;

    while (offset < len && conn->active && !conn->closing && !conn->close_after_flush) {
        const char *p = data + offset;
        size_t rem = len - offset;

        if (conn->discarding_oversized) {
            const char *nl = (const char *)memchr(p, '\n', rem);
            if (!nl) {
                /* Still discarding oversized line */
                return;
            }
            conn->discarding_oversized = false;
            offset += (size_t)(nl - p) + 1;
            continue;
        }

        const char *nl = (const char *)memchr(p, '\n', rem);
        if (nl) {
            size_t chunk_len = (size_t)(nl - p);
            size_t total_with_nl = conn->recv_len + chunk_len + 1;

            if (total_with_nl > PROTOCOL_MAX_LINE_LEN) {
                conn->recv_len = 0;
                network_send_err(conn, 0, false, ERR_LINE_TOO_LONG);
                offset += chunk_len + 1;
                continue;
            }

            char line_buf[PROTOCOL_MAX_LINE_LEN + 1];
            if (conn->recv_len > 0) {
                memcpy(line_buf, conn->recv_buf, conn->recv_len);
            }
            if (chunk_len > 0) {
                memcpy(line_buf + conn->recv_len, p, chunk_len);
            }
            size_t line_len = conn->recv_len + chunk_len;
            conn->recv_len = 0;

            if (line_len > 0 && line_buf[line_len - 1] == '\r') {
                line_len--;
            }
            line_buf[line_len] = '\0';

            if (line_len > 0) {
                network_trace_log("C->S", conn, line_buf);
                lobby_on_line(conn, line_buf, now);
            }

            offset += chunk_len + 1;
        } else {
            if (conn->recv_len + rem >= PROTOCOL_MAX_LINE_LEN) {
                conn->recv_len = 0;
                conn->discarding_oversized = true;
                network_send_err(conn, 0, false, ERR_LINE_TOO_LONG);
                return;
            }
            memcpy(conn->recv_buf + conn->recv_len, p, rem);
            conn->recv_len += rem;
            return;
        }
    }
}

static void handle_recv(ClientConn *conn, int64_t now) {
    char tmp[4096];
    while (conn->active && !conn->closing && !conn->close_after_flush) {
        ssize_t n = recv(conn->fd, tmp, sizeof(tmp), 0);
        if (n > 0) {
            conn->last_active_time = now;
            process_incoming_bytes(conn, tmp, (size_t)n, now);
        } else if (n == 0) {
            conn->closing = true;
            break;
        } else {
            if (errno == EINTR) continue;
            if (errno == EAGAIN || errno == EWOULDBLOCK) break;
            conn->closing = true;
            break;
        }
    }
}

void network_poll_once(int timeout_ms) {
    if (g_listen_fd < 0) return;

    struct pollfd fds[MAX_CLIENTS + 1];
    int conn_map[MAX_CLIENTS + 1];
    nfds_t nfds = 0;

    fds[nfds].fd = g_listen_fd;
    fds[nfds].events = POLLIN;
    fds[nfds].revents = 0;
    conn_map[nfds] = -1;
    nfds++;

    for (int i = 0; i < MAX_CLIENTS; ++i) {
        ClientConn *c = &g_conns[i];
        if (!c->active || c->closing || c->fd < 0) continue;

        short ev = 0;
        if (!c->close_after_flush) {
            ev |= POLLIN;
        }
        if (c->send_len > 0) {
            ev |= POLLOUT;
        }
        fds[nfds].fd = c->fd;
        fds[nfds].events = ev;
        fds[nfds].revents = 0;
        conn_map[nfds] = i;
        nfds++;
    }

    int ready = poll(fds, nfds, timeout_ms);
    if (ready <= 0) {
        return;
    }

    int64_t now = monotonic_sec();

    if (fds[0].revents & POLLIN) {
        handle_accept(now);
    }

    for (nfds_t k = 1; k < nfds; ++k) {
        short rev = fds[k].revents;
        if (rev == 0) continue;

        ClientConn *c = &g_conns[conn_map[k]];
        if (!c->active || c->closing) continue;

        if (rev & (POLLERR | POLLNVAL)) {
            c->closing = true;
            continue;
        }

        if (rev & POLLOUT) {
            flush_send_buf(c);
            if (c->closing) continue;
        }

        if (rev & POLLIN) {
            handle_recv(c, now);
            if (c->closing) continue;
        }

        if (rev & POLLHUP) {
            c->closing = true;
        }
    }
}

void network_reap_closing(void) {
    for (int i = 0; i < MAX_CLIENTS; ++i) {
        ClientConn *c = &g_conns[i];
        if (c->active && c->closing) {
            lobby_on_disconnect(c);
            if (c->fd >= 0) {
                close(c->fd);
            }
            free(c->send_buf);
            reset_conn_slot(c);
        }
    }
}

void network_shutdown(void) {
    for (int i = 0; i < MAX_CLIENTS; ++i) {
        ClientConn *c = &g_conns[i];
        if (c->active) {
            lobby_on_disconnect(c);
            if (c->fd >= 0) {
                close(c->fd);
            }
            free(c->send_buf);
            reset_conn_slot(c);
        }
    }
    if (g_listen_fd >= 0) {
        close(g_listen_fd);
        g_listen_fd = -1;
    }
    g_bound_port = 0;
}
