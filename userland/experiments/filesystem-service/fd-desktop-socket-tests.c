/* SPDX-License-Identifier: BSD-2-Clause */
#include "aether_desktop_socket.h"
#define _GNU_SOURCE
#include "fd-fork-stage.h"
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/stat.h>
#include <sys/ioctl.h>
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
static int restoring, pathname, real_calls;
static uint32_t mode_reply = 0600;
int __real_stat(const char *p, struct stat *s)
{ assert(p && s); ++real_calls; return 23; }
int __real_lstat(const char *p, struct stat *s)
{ assert(p && s); ++real_calls; return 24; }
int __real_chmod(const char *p, mode_t mode)
{ assert(p && mode == 0600); ++real_calls; return 25; }
int __real_unlink(const char *p)
{ assert(p); ++real_calls; return 26; }
int __wrap_stat(const char *, struct stat *);
int __wrap_lstat(const char *, struct stat *);
int __wrap_chmod(const char *, mode_t);
int __wrap_unlink(const char *);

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
    if (restoring) {
        assert(req[4] == 13 && req[8] >= 16 && req[8] <= 31);
        answer = req[8] == 17 ? 91 : 0;
    }
    memcpy(reply, &answer, 4);
    if (pathname && req[4] == 14 && answer > 0)
        memcpy(reply + 4, &mode_reply, 4);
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
int __wrap_ioctl(int, unsigned long, ...);

#ifdef XCB_CONNECT_TEST
#define _xcb_socket __wrap_socket
#define getsockopt __wrap_getsockopt
#define setsockopt __wrap_setsockopt
#define connect __wrap_connect
#define close aether_desktop_socket_close
#include "xcb-open.h"
#endif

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
    assert(captured[8] == 16 && captured[12] == 1);
    assert(aether_desktop_socket_fcntl(fd, F_GETFD, 0) == FD_CLOEXEC);
    assert(aether_desktop_socket_fcntl(fd, F_SETFL, 0) == -1 && errno == EINVAL);
    assert(aether_desktop_socket_fcntl(fd, F_SETFL, O_RDWR | O_NONBLOCK) == 0);
    result = 0;
    assert(aether_desktop_socket_fcntl(fd, F_SETFD, 0) == 0);
    assert(captured[4] == 12 && captured[8] == 42 && captured[12] == 0);
    assert(!aether_desktop_socket_fcntl(fd, F_GETFD, 0));
    result = -EACCES;
    assert(aether_desktop_socket_fcntl(fd, F_SETFD, FD_CLOEXEC) == -1 && errno == EACCES);
    assert(!aether_desktop_socket_fcntl(fd, F_GETFD, 0));
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    memcpy(addr.sun_path, "/tmp/one", 9);
    result = 0;
    assert(!__wrap_bind(fd, (struct sockaddr *)&addr, sizeof(addr)));
    uint32_t header[] = {0x534b, 2, 42, 8};
    assert(!memcmp(captured, header, 16));
    assert(!memcmp(captured + 16, "/tmp/one", 8));
    assert(!__wrap_listen(fd, 2) && captured[12] == 2);
    memcpy(addr.sun_path, "/tmp/.X11-unix/X0", 18);
    assert(!__wrap_bind(fd, (struct sockaddr *)&addr, sizeof(addr)));
    assert(captured[4] == 2 && captured[12] == 7 &&
           !memcmp(captured + 16, "/tmp/X0", 7));
    assert(!__wrap_connect(fd, (struct sockaddr *)&addr, sizeof(addr)));
    assert(captured[4] == 4 && captured[12] == 7 &&
           !memcmp(captured + 16, "/tmp/X0", 7));
    assert(!__wrap_connect(fd, (struct sockaddr *)&addr,
                          offsetof(struct sockaddr_un, sun_path) + 17));
#ifdef XCB_CONNECT_TEST
    pairing = 1; /* Allocate a handle, then acknowledge connect and close. */
    int display = _xcb_open_unix(NULL, "/tmp/.X11-unix/X0");
    assert(display == 17);
    assert(captured[4] == 4 && captured[12] == 7 &&
           !memcmp(captured + 16, "/tmp/X0", 7));
    assert(!aether_desktop_socket_close(display));
    pairing = 0;
#endif
    int alias_calls = calls;
    addr.sun_path[18] = 'x';
    assert(__wrap_connect(fd, (struct sockaddr *)&addr, sizeof(addr)) == -1 && errno == EINVAL);
    addr.sun_path[18] = 0;
    const char *bad_paths[] = {"/tmp/.X11-unix/X1", "/tmp/.X11-unix/X00",
                              "/tmp/.X11-unix/X0/", "/tmp//.X11-unix/X0"};
    for (unsigned i = 0; i < sizeof(bad_paths) / sizeof(*bad_paths); ++i) {
        memset(addr.sun_path, 0, sizeof(addr.sun_path));
        strcpy(addr.sun_path, bad_paths[i]);
        assert(__wrap_bind(fd, (struct sockaddr *)&addr, sizeof(addr)) == -1 && errno == ENAMETOOLONG);
        assert(__wrap_connect(fd, (struct sockaddr *)&addr, sizeof(addr)) == -1 && errno == ENAMETOOLONG);
    }
    assert(calls == alias_calls);
    result = -11;
    assert(__wrap_accept4(fd, NULL, NULL, SOCK_NONBLOCK) == -1 && errno == 11);
    result = 77;
    int accepted = __wrap_accept4(fd, NULL, NULL, SOCK_NONBLOCK);
    assert(accepted == 17 && captured[12] == 17);
    result = 78;
    int filtered = __wrap_accept4(fd, NULL, NULL, SOCK_CLOEXEC);
    assert(filtered == 18 && captured[12] == 50);
    assert(aether_desktop_socket_fcntl(filtered, F_GETFD, 0) == FD_CLOEXEC);
    result = 0;
    assert(!aether_desktop_socket_close(filtered));
    result = 5;
    assert(__wrap_send(accepted, data, 24, MSG_DONTWAIT) == 5 && captured[12] == 16);
    assert(!memcmp(captured + 16, data, 16));
    result = 2;
    assert(__wrap_recv(accepted, data, 3, 0) == 2 && !memcmp(data, "okc", 3));
    result = 0;
    assert(!__wrap_recv(accepted, data, 1, 0));
    assert(__wrap_recv(accepted, NULL, 1, 0) == -1 && errno == EFAULT);
    assert(__wrap_recv(accepted, data, 1, MSG_PEEK) == -1 && errno == EOPNOTSUPP);
    int readable = -1, before_ioctl = calls;
    assert(__wrap_ioctl(99, FIONREAD, &readable) == -1 && errno == EBADF);
    assert(__wrap_ioctl(accepted, 0) == -1 && errno == EOPNOTSUPP);
    assert(__wrap_ioctl(accepted, FIONREAD, NULL) == -1 && errno == EFAULT);
    assert(calls == before_ioctl && readable == -1);
    for (result = 0; result <= 16; ++result) {
        errno = ERANGE;
        assert(!__wrap_ioctl(accepted, FIONREAD, &readable) && readable == result);
        assert(captured[4] == 17 && captured[8] == 77 && !captured[12]);
        for (unsigned i = 16; i < 32; ++i) assert(!captured[i]);
        assert(errno == ERANGE);
    }
    result = -ENOTCONN;
    assert(__wrap_ioctl(accepted, FIONREAD, &readable) == -1 && errno == ENOTCONN);
    assert(readable == 16 && stage.boot.context.client.live);
    result = 17;
    assert(__wrap_ioctl(accepted, FIONREAD, &readable) == -1 && errno == EIO);
    assert(readable == 16 && !stage.boot.context.client.live);
    stage.boot.context.client.live = 1;
    result = 0;
    dirty = 1;
    assert(__wrap_ioctl(accepted, FIONREAD, &readable) == -1 && errno == EIO);
    assert(readable == 16 && !stage.boot.context.client.live);
    stage.boot.context.client.live = 1;
    dirty = 0;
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
    pathname = 1;
    struct stat info;
    result = 8;
    errno = E2BIG;
    assert(!__wrap_stat("/tmp/one", &info));
    assert(errno == E2BIG && S_ISSOCK(info.st_mode) &&
           (info.st_mode & 0777) == 0600 && info.st_ino == 8 && info.st_nlink == 1);
    assert(captured[4] == 14 && captured[12] == 8);
    assert(!__wrap_lstat("/tmp/one", &info));
    assert(!__wrap_stat("/tmp/.X11-unix/X0", &info));
    assert(captured[4] == 14 && captured[12] == 7 &&
           !memcmp(captured + 16, "/tmp/X0", 7));
    assert(!__wrap_lstat("/tmp/.X11-unix/X0", &info));
    result = 0;
    assert(!__wrap_chmod("/tmp/.X11-unix/X0", 0600) && captured[4] == 15 && captured[12] == 7);
    assert(!__wrap_unlink("/tmp/.X11-unix/X0") && captured[4] == 16 && captured[12] == 7);
    alias_calls = calls;
    for (unsigned i = 0; i < sizeof(bad_paths) / sizeof(*bad_paths); ++i) {
        assert(__wrap_stat(bad_paths[i], &info) == -1 && errno == ENAMETOOLONG);
        assert(__wrap_lstat(bad_paths[i], &info) == -1 && errno == ENAMETOOLONG);
        assert(__wrap_chmod(bad_paths[i], 0600) == -1 && errno == ENAMETOOLONG);
        assert(__wrap_unlink(bad_paths[i]) == -1 && errno == ENAMETOOLONG);
    }
    assert(calls == alias_calls);
    assert(!__wrap_chmod("/tmp/one", 0640) && captured[4] == 15);
    uint32_t requested_mode;
    memcpy(&requested_mode, captured + 8, 4);
    assert(requested_mode == 0640);
    assert(!__wrap_unlink("/tmp/one") && captured[4] == 16);
    result = -ENOENT;
    memset(&info, 0xff, sizeof(info));
    assert(__wrap_stat("/tmp/one", &info) == -1 && errno == ENOENT && !info.st_mode);
    assert(__wrap_stat("/tmp/one", NULL) == -1 && errno == EFAULT);
    assert(__wrap_stat("/tmp/longer-than-sixteen", &info) == -1 && errno == ENAMETOOLONG);
    assert(__wrap_chmod("/tmp/one", 01000) == -1 && errno == EINVAL);
    assert(__wrap_stat("/usr/f", &info) == 23);
    assert(__wrap_lstat("/usr/f", &info) == 24);
    assert(__wrap_chmod("/usr/f", 0600) == 25);
    assert(__wrap_unlink("/usr/f") == 26 && real_calls == 4);
    pathname = 0;
    result = 0;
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
    transport = dirty = 0;
    stage.boot.context.client.live = 1;
    restoring = 1;
    int restore_calls = calls;
    assert(!aether_desktop_socket_restore() && calls == restore_calls + 16);
    restoring = 0;
    assert(aether_desktop_socket_fcntl(16, F_GETFD, 0) == -1 && errno == EBADF);
    assert(aether_desktop_socket_fcntl(17, F_GETFD, 0) == 0);
    result = 0;
    assert(!aether_desktop_socket_close(17) && captured[8] == 91);
    pathname = 1;
    result = 8;
    mode_reply = 01000;
    assert(__wrap_stat("/tmp/one", &info) == -1 && errno == EIO);
    assert(!stage.boot.context.client.live && !info.st_mode);
    return 0;
}
