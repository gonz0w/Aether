/* SPDX-License-Identifier: BSD-2-Clause */
/* One terminal adapter. Only its transport, startup state and clock are host
 * substitutes. The actual adapter constructs and validates both wire frames. */
#define _GNU_SOURCE
#include "aether_desktop_socket.h"
#include "fd-fork-stage.h"
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>

int __wrap_socket(int, int, int);
int __wrap_connect(int, const struct sockaddr *, socklen_t);
int __wrap_poll(struct pollfd *, nfds_t, int);
void terminal_frame(const unsigned char *, unsigned char *);

static struct aefd_fork stage;
static int busy, elapsed, interrupted;

struct aefd_fork *aefd_shell_fork_context(void) { return &stage; }
int64_t aefd_native_enter(struct aefd_native *n)
{
    assert(!busy && n == &stage.boot.context.native);
    busy = 1;
    return 0;
}
void aefd_native_leave(struct aefd_native *n)
{
    assert(busy && n == &stage.boot.context.native);
    busy = 0;
}
int64_t aefd_native_control(struct aefd_native *n, const unsigned char req[32],
                            unsigned char reply[32])
{
    assert(busy && n == &stage.boot.context.native);
    terminal_frame(req, reply);
    return 0;
}
void aefd_client_abort(struct aefd_client *client) { (void)client; abort(); }
int64_t aefd_native_trap(void *ctx, uint64_t op, uint64_t fd, uint64_t addr,
                         uint64_t len, uint64_t flags)
{
    (void)ctx; (void)op; (void)fd; (void)addr; (void)len; (void)flags;
    abort();
}
int __real_stat(const char *p, struct stat *s) { (void)p; (void)s; abort(); }
int __real_lstat(const char *p, struct stat *s) { (void)p; (void)s; abort(); }
int __real_chmod(const char *p, mode_t m) { (void)p; (void)m; abort(); }
int __real_unlink(const char *p) { (void)p; abort(); }

/* Start just before a second boundary to exercise nanosecond borrowing. */
int stream_clock(clockid_t id, struct timespec *ts)
{
    assert(id == CLOCK_MONOTONIC);
    ts->tv_sec = (999 + elapsed) / 1000;
    ts->tv_nsec = ((999 + elapsed) % 1000) * 1000000L;
    return 0;
}
int stream_sleep(const struct timespec *delay, struct timespec *left)
{
    assert(!left && !delay->tv_sec && delay->tv_nsec == 1000000 && elapsed < 4);
    if (interrupted) {
        errno = EINTR;
        return -1;
    }
    ++elapsed;
    return 0;
}

static int connect_path(const char *path)
{
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    assert(strlen(path) < sizeof(addr.sun_path));
    strcpy(addr.sun_path, path);
    return __wrap_connect(16, (const struct sockaddr *)&addr, sizeof(addr));
}
void terminal_open(void)
{
    stage.boot.phase = 2;
    stage.boot.context.state = stage.boot.context.client.live = 1;
    assert(__wrap_socket(AF_UNIX, SOCK_STREAM, 0) == 16);
    assert(connect_path("/tmp/f") == -1 && errno == EACCES);
    assert(connect_path("/tmp/.X11-unix/X0") == 0);
    assert(!busy);
}
void terminal_fill(void)
{
    const char data[] = "0123456789abcdefABCDEFGHIJKLMNOP";
    assert(aether_desktop_socket_write(16, data, 32) == 16);
    assert(aether_desktop_socket_write(16, data + 16, 16) == 16);
    /* The transport returns Aether errno numbers even on a Darwin host. */
    assert(aether_desktop_socket_write(16, "!", 1) == -1 && errno == 11);
    struct pollfd p = {16, POLLOUT, 0};
    assert(__wrap_poll(&p, 1, 2) == 0 && !p.revents && elapsed == 2);
    interrupted = 1;
    assert(__wrap_poll(&p, 1, 2) == -1 && errno == EINTR && !p.revents);
    interrupted = 0;
}
void terminal_resume(void)
{
    struct pollfd p = {16, POLLOUT, 0};
    assert(__wrap_poll(&p, 1, 0) == 1 && p.revents == POLLOUT);
    assert(aether_desktop_socket_write(16, "xyz!", 4) == 3);
}
void terminal_lost(void)
{
    struct pollfd p = {16, POLLIN | POLLOUT, 0};
    assert(__wrap_poll(&p, 1, 0) == 1 && p.revents == (POLLIN | POLLHUP));
    char buf[16] = {0};
    assert(aether_desktop_socket_read(16, buf, sizeof(buf)) == 4);
    assert(!memcmp(buf, "tail", 4));
    assert(aether_desktop_socket_read(16, buf, sizeof(buf)) == 0);
    assert(aether_desktop_socket_write(16, "!", 1) == -1 && errno == EPIPE);
    assert(aether_desktop_socket_close(16) == 0);
    assert(aether_desktop_socket_read(16, buf, 1) == -1 && errno == EBADF);
    assert(!busy);
}
void terminal_fresh(void)
{
    char byte;
    assert(aether_desktop_socket_read(16, &byte, 1) == -1 && errno == 11);
    assert(aether_desktop_socket_write(16, "new", 3) == 3);
    assert(aether_desktop_socket_close(16) == 0);
    assert(!busy);
}
