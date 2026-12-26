/* SPDX-License-Identifier: BSD-2-Clause */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifndef AETHER_MFL_HOST_TEST
#include <sys/auxv.h>
#endif
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/uio.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>
#ifndef AETHER_MFL_HOST_TEST
#include <event2/listener.h>
#else
struct event_base;
struct evconnlistener;
typedef void (*evconnlistener_cb)(struct evconnlistener *, int,
                                  struct sockaddr *, int, void *);
extern struct evconnlistener *evconnlistener_new(struct event_base *,
                                                 evconnlistener_cb, void *,
                                                 unsigned, int, int);
#endif
#ifdef AETHER_MFL_HOST_TEST
#define SOCK_NONBLOCK 0x800
#define SOCK_CLOEXEC 0x80000
extern long memtrap(unsigned long, unsigned long, unsigned long, unsigned long,
                    unsigned long);
extern unsigned long getauxval(unsigned long);
#else
#include "../../../../../user/native-memory/adapter.h"
#endif
unsigned long aesp_clock_token;
static unsigned long reader, writer;
static int accepted, ready, subscribed, disconnected, retired;
static unsigned reconnects, limit = 1;
static unsigned at;
static int move(unsigned long cap, unsigned char b[32], int output)
{
    unsigned done = 0;
    for (unsigned tries = 0; tries < 100000 && done < 32; tries++) {
        long n = memtrap(output ? 0x24002 : 0x24001, cap, (uintptr_t)(b + done),
                         32 - done, 0);
        if (n == -11) {
            memtrap(0x1fffe, 0, 0, 0, 0);
            continue;
        }
        if (n <= 0 || n > 32 - done)
            return -1;
        done += (unsigned)n;
    }
    return done == 32 ? 0 : -1;
}
static int exchange(unsigned char b[32])
{
    if (!reader) {
        reader = getauxval(0xa001);
        writer = getauxval(0xa002);
    }
    if (!reader || !writer || move(writer, b, 1) || move(reader, b, 0) || b[0])
        return -1;
    return 0;
}
static int error(int e)
{
    errno = e;
    return -1;
}
/* Only the repeat owner sends 3 for its first disconnect. A 2 is final.
 * Gate each new accept on actual bufferevent close and owner acknowledgment. */
static int lost(const unsigned char b[32], int polling)
{
    if (b[3] != 2 && b[3] != 3)
        return b[3] > (unsigned)polling ? -1 : 0;
    if (!accepted || !ready || reconnects >= limit ||
        (b[3] == 3 && reconnects) ||
        (disconnected && b[3] != limit - reconnects + 1) ||
        (!polling && (b[1] || b[2])) ||
        memcmp(b + 4, (unsigned char[28]){0}, 28))
        return -1;
    if (!reconnects)
        limit = b[3] - 1;
    disconnected = 1;
    return 1;
}
/* libevent initializes its internal pipe even without signal handlers.
 * One poll base, one local FIFO. No descriptor leaves this process. */
static unsigned char fifo[64];
static size_t used;
static int created, input_open, output_open;
int __wrap_evutil_make_internal_pipe_(int ends[2])
{
    if (created)
        return error(EMFILE);
    ends[0] = 4;
    ends[1] = 5;
    created = input_open = output_open = 1;
    return 0;
}
static int isfd(int fd)
{
    return fd == 3 || (fd == 4 && input_open) || (fd == 5 && output_open) ||
           fd == 6 || fd == 7 || (fd == 8 && accepted);
}
ssize_t __wrap_read(int fd, void *out, size_t count)
{
    if (fd == 4 && input_open) {
        if (!used && output_open && count)
            return error(EAGAIN);
        size_t n = count < used ? count : used;
        if (n) {
            memcpy(out, fifo, n);
            used -= n;
            memmove(fifo, fifo + n, used);
        }
        return (ssize_t)n;
    }
    if (fd != 3 && !(fd == 8 && accepted))
        return error(EBADF);
    if (fd == 8 && disconnected)
        return 0;
    if (!count)
        return 0;
    /* Manager packets share the 16-byte pair transfer bound. The Go
     * stream has only a one-byte peek and subscription boundary. */
    size_t limit = fd == 3 ? 16 : 1;
    size_t requested = count < limit ? count : limit;
    unsigned char b[32] = {fd == 3 ? 22 : 16, (unsigned char)requested};
    if (exchange(b))
        return error(EIO);
    if (fd == 8 && lost(b, 0))
        return disconnected ? 0 : error(EPROTO);
    if (b[1] > requested)
        return error(EPROTO);
    if (!b[1])
        return error(EAGAIN);
    memcpy(out, b + 2, b[1]);
    if (fd == 8 && !subscribed) {
        static const char match[] = "set window_name\n";
        if (b[2] == (unsigned char)match[at])
            at++;
        else
            at = 0;
        if (at == sizeof(match) - 1)
            subscribed = 1;
    }
    return b[1];
}
ssize_t __wrap_write(int fd, const void *data, size_t count)
{
    if (fd == 5 && output_open) {
        if (!count)
            return 0;
        if (!input_open)
            return error(EPIPE);
        if (used == sizeof fifo)
            return error(EAGAIN);
        size_t room = sizeof fifo - used;
        size_t n = count < room ? count : room;
        memcpy(fifo + used, data, n);
        used += n;
        return (ssize_t)n;
    }
    if (fd != 6 && !(fd == 8 && accepted))
        return error(EBADF);
    if (!count)
        return 0;
    if (fd == 8 && disconnected)
        return error(EPIPE);
    unsigned n = count > 30 ? 30 : (unsigned)count;
    unsigned char b[32] = {fd == 6 ? 23 : 17, n};
    memcpy(b + 2, data, n);
    if (exchange(b))
        return error(EIO);
    if (fd == 8 && lost(b, 0))
        return error(disconnected ? EPIPE : EPROTO);
    if (fd == 8)
        return n;
    if (b[1] > n)
        return error(EPROTO);
    return b[1] ? b[1] : error(EAGAIN);
}
ssize_t __wrap_readv(int fd, const struct iovec *v, int n)
{
    if (n < 0 || n > 16)
        return error(EINVAL);
    for (int i = 0; i < n; i++)
        if (v[i].iov_len)
            return __wrap_read(fd, v[i].iov_base, v[i].iov_len);
    return 0;
}
ssize_t __wrap_writev(int fd, const struct iovec *v, int n)
{
    if (n < 0 || n > 16)
        return error(EINVAL);
    ssize_t total = 0;
    for (int i = 0; i < n; i++) {
        ssize_t r = __wrap_write(fd, v[i].iov_base, v[i].iov_len);
        if (r < 0)
            return total ? total : r;
        total += r;
        if ((size_t)r != v[i].iov_len)
            break;
    }
    return total;
}
int __wrap_poll(struct pollfd *fds, nfds_t count, int ms)
{
    if (count > 16 || ms < -1)
        return error(EINVAL);
    if (subscribed && !ready) {
        unsigned char r[32] = {19};
        if (exchange(r))
            return error(EIO);
        ready = 1;
    }
    long start = 0;
    if (ms > 0) {
        start = memtrap(0x28013, aesp_clock_token, 0, 0, 0);
        if (start < 0)
            return error((int)-start);
    }
    for (unsigned tries = 0; tries < 100000; tries++) {
        unsigned char b[32] = {24};
        if (exchange(b))
            return error(EIO);
        if (lost(b, 1) < 0)
            return error(EPROTO);
        int n = 0;
        for (nfds_t i = 0; i < count; i++) {
            int fd = fds[i].fd;
            short ev = 0;
            if (fd < 0) {
                fds[i].revents = 0;
                continue;
            }
            if (!isfd(fd))
                ev = POLLNVAL;
            else if (fd == 4)
                ev = (used ? POLLIN : 0) | (output_open ? 0 : POLLHUP);
            else if (fd == 5)
                ev = !input_open ? POLLERR : (used < sizeof fifo ? POLLOUT : 0);
            else if (fd == 7 && !accepted && !retired)
                ev = POLLIN;
            else if (fd == 3 && b[1])
                ev = POLLIN;
            else if (fd == 6 && b[2])
                ev = POLLOUT;
            else if (fd == 8 && disconnected)
                ev = POLLHUP;
            else if (fd == 8)
                ev = (b[3] ? POLLIN : 0) | POLLOUT;
            fds[i].revents =
                ev & (fds[i].events | POLLNVAL | POLLERR | POLLHUP);
            n += fds[i].revents != 0;
        }
        if (n || ms == 0)
            return n;
        memtrap(0x1fffe, 0, 0, 0, 0);
        if (ms > 0) {
            long now = memtrap(0x28013, aesp_clock_token, 0, 0, 0);
            if (now < start)
                return error(EIO);
            if ((uint64_t)(now - start) >= (uint64_t)ms * 1000000)
                return 0;
        }
    }
    return error(ETIMEDOUT);
}
int __wrap_accept(int fd, struct sockaddr *a, socklen_t *n)
{
    (void)a;
    (void)n;
    if (fd != 7)
        return error(EBADF);
    if (accepted || retired)
        return error(EAGAIN);
    accepted = 1;
    return 8;
}
int __wrap_accept4(int fd, struct sockaddr *a, socklen_t *n, int flags)
{
    if (flags & ~(SOCK_NONBLOCK | SOCK_CLOEXEC))
        return error(EINVAL);
    return __wrap_accept(fd, a, n);
}
int __wrap_close(int fd)
{
    if (!isfd(fd))
        return error(EBADF);
    if (fd == 8) {
        accepted = 0;
        retired = 1;
        if (disconnected && reconnects < limit) {
            unsigned char close_ack[32] = {27};
            if (exchange(close_ack) ||
                memcmp(close_ack, (unsigned char[32]){0}, 32))
                return error(EIO);
            ++reconnects;
            ready = subscribed = disconnected = retired = 0;
            at = 0;
        }
    }
    if (fd == 4)
        input_open = 0;
    if (fd == 5)
        output_open = 0;
    return 0;
}
int __wrap_fcntl(int fd, int cmd, ...)
{
    if (!isfd(fd))
        return error(EBADF);
    if (cmd == F_GETFL)
        return O_NONBLOCK;
    if (cmd == F_GETFD)
        return FD_CLOEXEC;
    if (cmd == F_SETFL || cmd == F_SETFD)
        return 0;
    return error(EINVAL);
}
int __wrap_clock_gettime(clockid_t clock, struct timespec *t)
{
    if (clock != CLOCK_MONOTONIC || !t)
        return error(EINVAL);
    long n = memtrap(0x28013, aesp_clock_token, 0, 0, 0);
    if (n < 0)
        return error(-n);
    t->tv_sec = n / 1000000000;
    t->tv_nsec = n % 1000000000;
    return 0;
}
int __wrap_gettimeofday(struct timeval *t, void *z)
{
    (void)z;
    struct timespec ts;
    if (__wrap_clock_gettime(CLOCK_MONOTONIC, &ts))
        return -1;
    t->tv_sec = ts.tv_sec;
    t->tv_usec = ts.tv_nsec / 1000;
    return 0;
}
int __wrap_getpid(void) { return 1; }
struct evconnlistener *
__wrap_evconnlistener_new_bind(struct event_base *b, evconnlistener_cb cb,
                               void *ctx, unsigned flags, int backlog,
                               const struct sockaddr *a, int len)
{
    (void)backlog;
    if (!a || len != sizeof(struct sockaddr_un) || a->sa_family != AF_UNIX ||
        strcmp(((const struct sockaddr_un *)a)->sun_path, "/private/FvwmMFL"))
        return NULL;
    return evconnlistener_new(b, cb, ctx, flags, 0, 7);
}
long __aether_io(unsigned long op, unsigned long a, unsigned long b,
                 unsigned long c)
{
    (void)op;
    (void)a;
    (void)b;
    (void)c;
    return -38;
}
