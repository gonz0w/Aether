/* SPDX-License-Identifier: BSD-2-Clause */
#define _GNU_SOURCE
#include "aether_desktop_socket.h"
#include "fd-fork-stage.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#ifndef SOCK_NONBLOCK
#define SOCK_NONBLOCK 04000
#endif
#ifndef SOCK_CLOEXEC
#define SOCK_CLOEXEC 02000000
#endif
#include <sys/un.h>
#include <time.h>

enum { SOCKET = 1, BIND, LISTEN, CONNECT, ACCEPT, SEND, RECEIVE, CLOSE,
       READY, PIPE_READY, PAIR };
enum { FIRST = 16, SLOTS = 16 };
struct descriptor { int handle, flags, keepalive, reuseaddr; };
static struct descriptor sockets[SLOTS];

static int fail(int error) { errno = error; return -1; }
static struct descriptor *lookup(int fd)
{
    if (fd < FIRST || fd >= FIRST + SLOTS || !sockets[fd - FIRST].handle)
        return NULL;
    return &sockets[fd - FIRST];
}
static int slot(void)
{
    for (int i = 0; i < SLOTS; ++i)
        if (!sockets[i].handle)
            return i;
    return fail(EMFILE);
}

/* The owner authenticates each request. Never repeat an uncertain operation. */
static int exchange(unsigned op, int handle, const void *input,
                    void *output, size_t count)
{
    int saved = errno;
    struct aefd_startup *boot = &aefd_shell_fork_context()->boot;
    struct aefd_native *native = &boot->context.native;
    if (boot->phase != 2 || boot->context.state != 1 || !boot->context.client.live)
        return fail(EIO);
    unsigned char request[32] = {0}, reply[32] = {0};
    uint32_t header[4] = {0x534b, op, (uint32_t)handle, (uint32_t)count};
    memcpy(request, header, sizeof(header));
    if (input)
        memcpy(request + 16, input, count);
    int64_t entered = aefd_native_enter(native);
    if (entered)
        return fail(entered == -16 ? EBUSY : EIO);
    int valid = !aefd_native_control(native, request, reply);
    int32_t result = 0;
    memcpy(&result, reply, sizeof(result));
    if (result < 0)
        valid &= result >= -4095;
    else if (op == SOCKET || op == ACCEPT)
        valid &= result > 0;
    else if (op == RECEIVE || op == SEND)
        valid &= (size_t)result <= count && (op != SEND || !count || result);
    else if (op == READY || op == PIPE_READY)
        valid &= !(result & ~(POLLIN | POLLOUT | POLLERR | POLLHUP));
    else
        valid &= result == 0;
    for (unsigned i = 4; i < sizeof(reply); ++i)
        if (i < 16 || op != RECEIVE || result <= 0 || i - 16 >= (unsigned)result)
            valid &= reply[i] == 0;
    if (!valid)
        aefd_client_abort(&boot->context.client);
    else if (op == RECEIVE && result > 0)
        memcpy(output, reply + 16, (size_t)result);
    aefd_native_leave(native);
    if (!valid || result < 0)
        return fail(valid ? -result : EIO);
    errno = saved;
    return result;
}
int __wrap_socket(int domain, int type, int protocol)
{
    if (domain != AF_UNIX)
        return fail(EAFNOSUPPORT);
    if ((type & ~(SOCK_NONBLOCK | SOCK_CLOEXEC)) != SOCK_STREAM || protocol)
        return fail(EPROTONOSUPPORT);
    int at = slot();
    if (at < 0)
        return -1;
    int handle = exchange(SOCKET, 0, NULL, NULL, 0);
    if (handle < 0)
        return -1;
    sockets[at] = (struct descriptor){.handle = handle, .flags = type & SOCK_CLOEXEC ? FD_CLOEXEC : 0};
    return FIRST + at;
}
int __wrap_socketpair(int domain, int type, int protocol, int pair[2])
{
    if (!pair) return fail(EFAULT);
    int first = __wrap_socket(domain, type, protocol);
    if (first < 0) return -1;
    int second = __wrap_socket(domain, type, protocol);
    if (second < 0) {
        int saved = errno;
        (void)aether_desktop_socket_close(first);
        errno = saved;
        return -1;
    }
    int result = exchange(PAIR, lookup(first)->handle, NULL, NULL,
                           lookup(second)->handle);
    if (result < 0) {
        int saved = errno;
        (void)aether_desktop_socket_close(first);
        (void)aether_desktop_socket_close(second);
        errno = saved;
        return -1;
    }
    pair[0] = first;
    pair[1] = second;
    return 0;
}
static int named(unsigned op, int fd, const struct sockaddr *addr, socklen_t len)
{
    struct descriptor *d = lookup(fd);
    if (!d)
        return fail(EBADF);
    if (!addr || len <= offsetof(struct sockaddr_un, sun_path) ||
        len > sizeof(struct sockaddr_un))
        return fail(EINVAL);
    const struct sockaddr_un *un = (const struct sockaddr_un *)addr;
    if (un->sun_family != AF_UNIX || !un->sun_path[0])
        return fail(EAFNOSUPPORT);
    size_t count = len - offsetof(struct sockaddr_un, sun_path);
    size_t size = strnlen(un->sun_path, count);
    if (!size || size > 16)
        return fail(ENAMETOOLONG);
    return exchange(op, d->handle, un->sun_path, NULL, size);
}
int __wrap_bind(int fd, const struct sockaddr *addr, socklen_t len)
{ return named(BIND, fd, addr, len); }
int __wrap_connect(int fd, const struct sockaddr *addr, socklen_t len)
{ return named(CONNECT, fd, addr, len); }
int __wrap_listen(int fd, int backlog)
{
    struct descriptor *d = lookup(fd);
    if (!d)
        return fail(EBADF);
    if (backlog < 0)
        return fail(EINVAL);
    return exchange(LISTEN, d->handle, NULL, NULL, (unsigned)(backlog > 6 ? 6 : backlog));
}
int __wrap_accept4(int fd, struct sockaddr *addr, socklen_t *len, int flags)
{
    struct descriptor *d = lookup(fd);
    if (!d)
        return fail(EBADF);
    if (flags & ~(SOCK_NONBLOCK | SOCK_CLOEXEC))
        return fail(EINVAL);
    if ((addr && !len) || (!addr && len))
        return fail(EFAULT);
    int at = slot();
    if (at < 0)
        return -1;
    int handle = exchange(ACCEPT, d->handle, NULL, NULL, 0);
    if (handle < 0)
        return -1;
    sockets[at] = (struct descriptor){.handle = handle, .flags = flags & SOCK_CLOEXEC ? FD_CLOEXEC : 0};
    if (addr) {
        struct sockaddr_un peer = {.sun_family = AF_UNIX};
        socklen_t size = offsetof(struct sockaddr_un, sun_path);
        memcpy(addr, &peer, *len < size ? *len : size);
        *len = size;
    }
    return at + FIRST;
}
int __wrap_accept(int fd, struct sockaddr *addr, socklen_t *len)
{ return __wrap_accept4(fd, addr, len, 0); }

static ssize_t transfer(unsigned op, int fd, const void *input, void *output,
                        size_t count)
{
    struct descriptor *d = lookup(fd);
    if (!d)
        return fail(EBADF);
    uintptr_t address = (uintptr_t)(input ? input : output);
    if (count > SSIZE_MAX)
        return fail(EINVAL);
    if (count && (!address || count > UINTPTR_MAX - address))
        return fail(EFAULT);
    return exchange(op, d->handle, input, output, count > 16 ? 16 : count);
}
ssize_t aether_desktop_socket_read(int fd, void *data, size_t len)
{ return transfer(RECEIVE, fd, NULL, data, len); }
ssize_t aether_desktop_socket_write(int fd, const void *data, size_t len)
{ return transfer(SEND, fd, data, NULL, len); }
ssize_t __wrap_send(int fd, const void *data, size_t len, int flags)
{
    if (flags & ~(MSG_DONTWAIT | MSG_NOSIGNAL))
        return fail(EOPNOTSUPP);
    return aether_desktop_socket_write(fd, data, len);
}
ssize_t __wrap_recv(int fd, void *data, size_t len, int flags)
{
    if (flags & ~MSG_DONTWAIT)
        return fail(EOPNOTSUPP);
    return aether_desktop_socket_read(fd, data, len);
}
ssize_t __wrap_sendto(int fd, const void *data, size_t len, int flags,
                      const struct sockaddr *addr, socklen_t addrlen)
{
    if (addr || addrlen)
        return fail(EISCONN);
    return __wrap_send(fd, data, len, flags);
}
ssize_t __wrap_recvfrom(int fd, void *data, size_t len, int flags,
                        struct sockaddr *addr, socklen_t *addrlen)
{
    if (addr || addrlen)
        return fail(EOPNOTSUPP);
    return __wrap_recv(fd, data, len, flags);
}
int aether_desktop_socket_close(int fd)
{
    struct descriptor *d = lookup(fd);
    if (!d)
        return fail(EBADF);
    int result = exchange(CLOSE, d->handle, NULL, NULL, 0);
    if (!result)
        *d = (struct descriptor){0};
    return result;
}
int aether_desktop_socket_fcntl(int fd, int command, int argument)
{
    struct descriptor *d = lookup(fd);
    if (!d)
        return fail(EBADF);
    switch (command) {
    case F_GETFD: return d->flags;
    case F_SETFD:
        if (argument & ~FD_CLOEXEC) return fail(EINVAL);
        d->flags = argument; return 0;
    case F_GETFL: return O_RDWR | O_NONBLOCK;
    case F_SETFL:
        if ((argument & ~(O_RDWR | O_NONBLOCK)) || !(argument & O_NONBLOCK))
            return fail(EINVAL);
        return 0;
    default: return fail(EOPNOTSUPP);
    }
}
int __wrap_getsockopt(int fd, int level, int option, void *data, socklen_t *len)
{
    struct descriptor *d = lookup(fd);
    if (!d) return fail(EBADF);
    if (level != SOL_SOCKET || !data || !len || *len < sizeof(int) ||
        (option != SO_ERROR && option != SO_TYPE &&
         option != SO_KEEPALIVE && option != SO_REUSEADDR))
        return fail(EOPNOTSUPP);
    int value = option == SO_TYPE ? SOCK_STREAM : option == SO_KEEPALIVE ?
                d->keepalive : option == SO_REUSEADDR ? d->reuseaddr : 0;
    memcpy(data, &value, sizeof(value));
    *len = sizeof(value);
    return 0;
}
int __wrap_setsockopt(int fd, int level, int option, const void *data, socklen_t len)
{
    struct descriptor *d = lookup(fd);
    if (!d) return fail(EBADF);
    if (level != SOL_SOCKET || (option != SO_REUSEADDR && option != SO_KEEPALIVE) ||
        !data || len != sizeof(int))
        return fail(EOPNOTSUPP);
    int value;
    memcpy(&value, data, sizeof(value));
    if (option == SO_KEEPALIVE) d->keepalive = !!value;
    else d->reuseaddr = !!value;
    return 0;
}
static int readiness(int fd)
{
    struct descriptor *d = lookup(fd);
    if (d)
        return exchange(READY, d->handle, NULL, NULL, 0);
    if (fd < 0 || fd >= (int)AEFD_BINDINGS_COUNT)
        return fail(EBADF);
    struct aefd_startup *b = &aefd_shell_fork_context()->boot;
    struct aefd_binding binding = b->context.map.slots[fd];
    if (binding.kind != AEFD_BIND_PIPE || binding.selector < 3 || binding.selector > 6)
        return fail(EBADF);
    unsigned object = (binding.selector - 3) / 2;
    return exchange(PIPE_READY, binding.selector, NULL, NULL,
                    b->context.native.generations[object]);
}
int __wrap_poll(struct pollfd *fds, nfds_t count, int timeout)
{
    if (count > 32) return fail(EINVAL);
    if (count && !fds) return fail(EFAULT);
    struct timespec start = {0}, now;
    if (timeout > 0 && clock_gettime(CLOCK_MONOTONIC, &start))
        return -1;
    for (;;) {
        int ready = 0;
        for (nfds_t i = 0; i < count; ++i) {
            fds[i].revents = 0;
            if (fds[i].fd < 0) continue;
            int events = readiness(fds[i].fd);
            if (events < 0) {
                if (errno != EBADF) return -1;
                fds[i].revents = POLLNVAL;
            } else {
                fds[i].revents = events & (fds[i].events | POLLERR | POLLHUP);
            }
            ready += !!fds[i].revents;
        }
        if (ready || !timeout) return ready;
        if (timeout > 0) {
            if (clock_gettime(CLOCK_MONOTONIC, &now)) return -1;
            int64_t seconds = (int64_t)now.tv_sec - (int64_t)start.tv_sec;
            long nanoseconds = now.tv_nsec - start.tv_nsec;
            if (nanoseconds < 0) {
                --seconds;
                nanoseconds += 1000000000;
            }
            if (seconds >= 0 && (seconds > timeout / 1000 ||
                seconds * 1000 + nanoseconds / 1000000 >= timeout))
                return 0;
        }
        const struct timespec pause = {0, 1000000};
        if (nanosleep(&pause, NULL)) return -1;
    }
}
int __wrap_ppoll(struct pollfd *fds, nfds_t count, const struct timespec *timeout,
                 const sigset_t *mask)
{
    if (mask) return fail(EOPNOTSUPP);
    if (!timeout) return __wrap_poll(fds, count, -1);
    if (timeout->tv_sec < 0 || timeout->tv_nsec < 0 || timeout->tv_nsec >= 1000000000 ||
        timeout->tv_sec > INT_MAX / 1000) return fail(EINVAL);
    int64_t ms = (int64_t)timeout->tv_sec * 1000 +
                  (timeout->tv_nsec + 999999) / 1000000;
    if (ms > INT_MAX) return fail(EINVAL);
    return __wrap_poll(fds, count, (int)ms);
}
void aether_ipc_mark(unsigned char mark)
{
    uint64_t word = mark;
    (void)aefd_native_trap(NULL, 0x10001, 1, (uintptr_t)&word, sizeof(word), 0);
}
