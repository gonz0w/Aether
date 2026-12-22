/* SPDX-License-Identifier: BSD-2-Clause */
#include "aether_desktop_socket.h"
#define _GNU_SOURCE
#include "fd-fork-stage.h"
#include <sys/socket.h>
#include <sys/un.h>
#include <poll.h>
#include <time.h>
#include <fcntl.h>
#ifndef SOCK_NONBLOCK
#define SOCK_NONBLOCK 04000
#define SOCK_CLOEXEC 02000000
#endif
#include <assert.h>
#include <errno.h>
#include <string.h>

static struct aefd_fork stage;
static int calls, busy, transport, dirty, pairing;
static int32_t result;
static unsigned char captured[32];

struct aefd_fork *aefd_shell_fork_context(void) { return &stage; }
int64_t aefd_native_enter(struct aefd_native *n)
{
    assert(n == &stage.boot.context.native);
    if (busy)
        return -16;
    busy = 1;
    return 0;
}
void aefd_native_leave(struct aefd_native *n)
{
    assert(busy && n == &stage.boot.context.native);
    busy = 0;
}
void aefd_client_abort(struct aefd_client *client) { client->live = 0; }
int64_t aefd_native_trap(void *ctx, uint64_t op, uint64_t fd, uint64_t addr,
                         uint64_t len, uint64_t flags)
{
    assert(!ctx && op == 0x10001 && fd == 1 && len == 8 && !flags);
    assert(*(uint64_t *)(uintptr_t)addr == 161);
    return 8;
}
int64_t aefd_native_control(struct aefd_native *n, const unsigned char req[32],
                            unsigned char reply[32])
{
    assert(busy && n == &stage.boot.context.native);
    ++calls;
    memcpy(captured, req, 32);
    int32_t answer = pairing ? (req[4] == 1 ? 100 + pairing++ : 0) : result;
    memcpy(reply, &answer, 4);
    if (req[4] == 7 && result == 2)
        memcpy(reply + 16, "ok", 2);
    reply[31] = dirty;
    return transport;
}
int __wrap_socket(int, int, int);
int __wrap_socketpair(int, int, int, int[2]);
int __wrap_bind(int, const struct sockaddr *, socklen_t);
int __wrap_connect(int, const struct sockaddr *, socklen_t);
int __wrap_listen(int, int);
int __wrap_accept4(int, struct sockaddr *, socklen_t *, int);
ssize_t __wrap_send(int, const void *, size_t, int);
ssize_t __wrap_recv(int, void *, size_t, int);
int __wrap_poll(struct pollfd *, nfds_t, int);
int __wrap_setsockopt(int, int, int, const void *, socklen_t);
int __wrap_getsockopt(int, int, int, void *, socklen_t *);

int main(void)
{
    char data[24] = "abcdefghijklmnopqrstuvw";
    aether_ipc_mark(161);
    assert(__wrap_socket(AF_UNIX, SOCK_STREAM, 0) == -1 && errno == EIO);
    stage.boot.phase = 2;
    stage.boot.context.state = stage.boot.context.client.live = 1;
    busy = 1;
    assert(__wrap_socket(AF_UNIX, SOCK_STREAM, 0) == -1 && errno == EBUSY && !calls);
    busy = 0;
    assert(__wrap_socket(AF_INET, SOCK_STREAM, 0) == -1 && errno == EAFNOSUPPORT);
    result = 42;
    int fd = __wrap_socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    assert(fd == 16);
    assert(aether_desktop_socket_fcntl(fd, F_GETFD, 0) == FD_CLOEXEC);
    assert(aether_desktop_socket_fcntl(fd, F_SETFL, 0) == -1 && errno == EINVAL);
    assert(aether_desktop_socket_fcntl(fd, F_SETFL, O_RDWR | O_NONBLOCK) == 0);
    assert(aether_desktop_socket_fcntl(fd, F_SETFD, 0) == 0);
    assert(!aether_desktop_socket_fcntl(fd, F_GETFD, 0));
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    memcpy(addr.sun_path, "/tmp/one", 9);
    result = 0;
    assert(!__wrap_bind(fd, (struct sockaddr *)&addr, sizeof(addr)));
    uint32_t header[] = {0x534b, 2, 42, 8};
    assert(!memcmp(captured, header, 16));
    assert(!memcmp(captured + 16, "/tmp/one", 8));
    assert(!__wrap_listen(fd, 2) && captured[12] == 2);
    result = -11;
    assert(__wrap_accept4(fd, NULL, NULL, SOCK_NONBLOCK) == -1 && errno == 11);
    result = 77;
    int accepted = __wrap_accept4(fd, NULL, NULL, SOCK_NONBLOCK);
    assert(accepted == 17);
    result = 5;
    assert(__wrap_send(accepted, data, 24, MSG_DONTWAIT) == 5 && captured[12] == 16);
    assert(!memcmp(captured + 16, data, 16));
    result = 2;
    assert(__wrap_recv(accepted, data, 3, 0) == 2 && !memcmp(data, "okc", 3));
    result = 0;
    assert(!__wrap_recv(accepted, data, 1, 0));
    assert(__wrap_recv(accepted, NULL, 1, 0) == -1 && errno == EFAULT);
    assert(__wrap_recv(accepted, data, 1, MSG_PEEK) == -1 && errno == EOPNOTSUPP);
    result = POLLIN | POLLHUP;
    struct pollfd fds[] = {{fd, POLLIN, 0}, {-1, POLLIN, 0}, {99, POLLIN, 0}};
    assert(__wrap_poll(fds, 3, 0) == 2);
    assert(fds[0].revents == (POLLIN | POLLHUP) && !fds[1].revents &&
           fds[2].revents == POLLNVAL);
    stage.boot.context.map.slots[3].kind = AEFD_BIND_PIPE;
    stage.boot.context.map.slots[3].selector = 3;
    stage.boot.context.native.generations[0] = 2;
    struct pollfd pipe = {3, POLLIN, 0};
    assert(__wrap_poll(&pipe, 1, 0) == 1 && captured[4] == 10 && captured[12] == 2);
    result = 0;
    struct timespec before, after;
    assert(!clock_gettime(CLOCK_MONOTONIC, &before));
    struct pollfd waiting = {accepted, POLLIN, 0};
    assert(!__wrap_poll(&waiting, 1, 2));
    assert(!clock_gettime(CLOCK_MONOTONIC, &after));
    assert((after.tv_sec - before.tv_sec) * 1000000000LL +
           after.tv_nsec - before.tv_nsec >= 2000000);
    int enabled = 1, value = 0;
    socklen_t option_size = sizeof(value);
    assert(!__wrap_setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &enabled, sizeof(enabled)));
    assert(!__wrap_getsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &value, &option_size));
    assert(value == 1 && option_size == sizeof(value));
    assert(!__wrap_listen(fd, SOMAXCONN) && captured[12] == 6);
    int pair[2] = {-1, -1};
    pairing = 1;
    assert(!__wrap_socketpair(AF_UNIX, SOCK_STREAM, 0, pair));
    assert(pair[0] == 18 && pair[1] == 19 && captured[4] == 11);
    pairing = 0;
    assert(!aether_desktop_socket_close(pair[0]));
    assert(!aether_desktop_socket_close(pair[1]));
    assert(!aether_desktop_socket_close(fd));
    assert(aether_desktop_socket_close(fd) == -1 && errno == EBADF);
    for (int i = 0; i < 4; ++i) {
        int before = calls;
        stage.boot.context.client.live = 1;
        transport = i == 0 ? -5 : 0;
        dirty = i == 1;
        result = i == 2 ? 4 : i == 3 ? -5000 : 2;
        assert(__wrap_recv(accepted, data, 3, 0) == -1 && errno == EIO);
        assert(!busy && !stage.boot.context.client.live);
        assert(aether_desktop_socket_close(accepted) == -1 && calls == before + 1);
    }
    return 0;
}
