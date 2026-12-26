/* SPDX-License-Identifier: BSD-2-Clause */
#include "socket-libc.h"
#include <errno.h>
#include <stdarg.h>
_Static_assert(sizeof(struct aesp_request) == 32 &&
                   offsetof(struct aesp_request, handle) == 8 &&
                   offsetof(struct aesp_request, bytes) == 16 &&
                   sizeof(struct aesp_reply) == 24,
               "selected 64-bit callback ABI");

static int fail(int error)
{
    errno = error;
    return -1;
}
static struct aesp_context *context(void)
{
    struct aesp_context *c = aesp_runtime();
    if (!c || !c->call || (c->reserved & 7) != 7) {
        errno = EIO;
        return NULL;
    }
    return c;
}
static int available(struct aesp_context *c, int first)
{
    for (int fd = first; fd < 16; ++fd)
        if (!(c->reserved & (1U << fd)) && !c->slots[fd].handle)
            return fd;
    return -1;
}
static int valid(struct aesp_context *c, int fd)
{
    return fd >= 0 && fd < 16 && !(c->reserved & (1U << fd)) &&
           c->slots[fd].handle;
}
static int call(struct aesp_context *c, unsigned operation, uint64_t handle,
                void *bytes, size_t length, struct aesp_reply *out)
{
    struct aesp_request request = {operation, handle, bytes, length};
    int result = c->call(c->transport, &request, out);
    switch (result) {
    case AESP_OK:
        return 0;
    case AESP_ACCESS:
        return fail(EACCES);
    case AESP_AGAIN:
        return fail(EAGAIN);
    case AESP_PIPE:
        return fail(EPIPE);
    case AESP_FULL:
        return fail(EMFILE);
    case AESP_BUSY:
        return fail(EBUSY);
    case AESP_UNSUPPORTED:
        return fail(EOPNOTSUPP);
    default:
        return fail(EIO);
    }
}
int socketpair(int domain, int type, int protocol, int fds[2])
{
    if (!fds)
        return fail(EFAULT);
    if (domain != AF_UNIX)
        return fail(EAFNOSUPPORT);
    if (protocol)
        return fail(EPROTONOSUPPORT);
    /* Waiting needs a separate dispatcher contract. Never simulate blocking. */
    if ((type & ~(SOCK_NONBLOCK | SOCK_CLOEXEC)) != SOCK_STREAM ||
        !(type & SOCK_NONBLOCK))
        return fail(EOPNOTSUPP);
    struct aesp_context *c = context();
    if (!c)
        return -1;
    int a = available(c, 0);
    int b = a < 0 ? -1 : available(c, a + 1);
    if (b < 0)
        return fail(EMFILE);
    struct aesp_reply out = {0};
    if (call(c, AESP_CREATE, 0, NULL, 0, &out))
        return -1;
    c->slots[a] = (struct aesp_slot){out.handles[0], !!(type & SOCK_CLOEXEC)};
    c->slots[b] = (struct aesp_slot){out.handles[1], !!(type & SOCK_CLOEXEC)};
    fds[0] = a;
    fds[1] = b;
    return 0;
}
static ssize_t io(int fd, void *bytes, size_t length, unsigned operation)
{
    struct aesp_context *c = context();
    if (!c)
        return -1;
    if (!valid(c, fd))
        return fail(EBADF);
    if (length && !bytes)
        return fail(EFAULT);
    struct aesp_reply out = {0};
    /* Owner bounds the transfer to sixteen bytes independently. */
    size_t count = length > 16 ? 16 : length;
    if (call(c, operation, c->slots[fd].handle, bytes, count, &out))
        return -1;
    if (out.count > count)
        return fail(EIO);
    return (ssize_t)out.count;
}
ssize_t read(int fd, void *bytes, size_t length)
{
    return io(fd, bytes, length, AESP_READ);
}
ssize_t write(int fd, const void *bytes, size_t length)
{
    return io(fd, (void *)bytes, length, AESP_WRITE);
}
ssize_t recv(int fd, void *bytes, size_t length, int flags)
{
    return flags ? fail(EOPNOTSUPP) : read(fd, bytes, length);
}
ssize_t send(int fd, const void *bytes, size_t length, int flags)
{
    return flags ? fail(EOPNOTSUPP) : write(fd, bytes, length);
}
int close(int fd)
{
    struct aesp_context *c = context();
    if (!c)
        return -1;
    if (!valid(c, fd))
        return fail(EBADF);
    struct aesp_reply out = {0};
    if (call(c, AESP_CLOSE, c->slots[fd].handle, NULL, 0, &out))
        return -1;
    c->slots[fd] = (struct aesp_slot){0};
    return 0;
}
static int duplicate(struct aesp_context *c, int fd, int first,
                     unsigned cloexec)
{
    if (first < 0 || first >= 16)
        return fail(EINVAL);
    int target = available(c, first);
    if (target < 0)
        return fail(EMFILE);
    struct aesp_reply out = {0};
    if (call(c, AESP_DUP, c->slots[fd].handle, NULL, 0, &out))
        return -1;
    c->slots[target] = (struct aesp_slot){out.handles[0], cloexec};
    return target;
}
int fcntl(int fd, int command, ...)
{
    struct aesp_context *c = context();
    if (!c)
        return -1;
    if (!valid(c, fd))
        return fail(EBADF);
    int argument = 0;
    if (command == F_SETFD || command == F_SETFL || command == F_DUPFD ||
        command == F_DUPFD_CLOEXEC) {
        va_list ap;
        va_start(ap, command);
        argument = va_arg(ap, int);
        va_end(ap);
    }
    switch (command) {
    case F_GETFD:
        return c->slots[fd].cloexec ? FD_CLOEXEC : 0;
    case F_SETFD:
        if (argument & ~FD_CLOEXEC)
            return fail(EINVAL);
        c->slots[fd].cloexec = !!argument;
        return 0;
    case F_DUPFD:
    case F_DUPFD_CLOEXEC:
        return duplicate(c, fd, argument, command == F_DUPFD_CLOEXEC);
    case F_GETFL:
    case F_SETFL: {
        struct aesp_reply out = {0};
        if (call(c, AESP_GETFL, c->slots[fd].handle, NULL, 0, &out))
            return -1;
        if (out.count != 1)
            return fail(EIO);
        if (command == F_GETFL)
            return O_RDWR | O_NONBLOCK;
        return argument == O_NONBLOCK || argument == (O_RDWR | O_NONBLOCK)
                   ? 0
                   : fail(EOPNOTSUPP);
    }
    default:
        return fail(EOPNOTSUPP);
    }
}
int dup(int fd) { return fcntl(fd, F_DUPFD, 0); }

/* One bounded stream operation joins vectors without exposing vector
 * boundaries. */
ssize_t writev(int fd, const struct iovec *vectors, int count)
{
    if (count < 0 || count > 16)
        return fail(EINVAL);
    if (count && !vectors)
        return fail(EFAULT);
    size_t total = 0;
    for (int i = 0; i < count; ++i) {
        if (vectors[i].iov_len > (size_t)PTRDIFF_MAX - total)
            return fail(EINVAL);
        total += vectors[i].iov_len;
        if (vectors[i].iov_len && !vectors[i].iov_base)
            return fail(EFAULT);
    }
    unsigned char bytes[16];
    size_t copied = 0;
    for (int i = 0; i < count && copied < sizeof bytes; ++i) {
        size_t n = vectors[i].iov_len;
        if (n > sizeof bytes - copied)
            n = sizeof bytes - copied;
        for (size_t j = 0; j < n; ++j)
            bytes[copied++] = ((const unsigned char *)vectors[i].iov_base)[j];
    }
    return write(fd, bytes, copied);
}
static int poll_scan(struct aesp_context *c, struct pollfd *fds, nfds_t count)
{
    int ready = 0;
    for (nfds_t i = 0; i < count; ++i) {
        fds[i].revents = 0;
        if (fds[i].fd < 0)
            continue;
        if (!valid(c, fds[i].fd)) {
            fds[i].revents = POLLNVAL;
            ++ready;
            continue;
        }
        struct aesp_reply out = {0};
        if (call(c, AESP_READY, c->slots[fds[i].fd].handle, NULL, 0, &out))
            return -1;
        if (out.count & ~7U)
            return fail(EIO);
        if (out.count & 1)
            fds[i].revents |= fds[i].events & POLLIN;
        if (out.count & 2)
            fds[i].revents |= fds[i].events & POLLOUT;
        if (out.count & 4)
            fds[i].revents |= POLLHUP;
        if (fds[i].revents)
            ++ready;
    }
    return ready;
}
int poll(struct pollfd *fds, nfds_t count, int timeout)
{
    if (count > 16)
        return fail(EINVAL);
    if (count && !fds)
        return fail(EFAULT);
    if (timeout < 0 || timeout > 100)
        return fail(EOPNOTSUPP);
    struct aesp_context *c = context();
    if (!c)
        return -1;
    if (!timeout)
        return poll_scan(c, fds, count);
    if (!c->now || !c->yield)
        return fail(EOPNOTSUPP);
    uint64_t previous;
    if (c->now(&previous))
        return fail(EIO);
    uint64_t interval = (uint64_t)timeout * 1000000;
    if (previous > UINT64_MAX - interval)
        return fail(EOVERFLOW);
    uint64_t deadline = previous + interval;
    for (unsigned attempts = 0; attempts < 100000; ++attempts) {
        int ready = poll_scan(c, fds, count);
        if (ready)
            return ready;
        uint64_t now;
        if (c->now(&now) || now < previous)
            return fail(EIO);
        if (now >= deadline)
            return 0;
        previous = now;
        c->yield();
    }
    /* A stalled clock or peer cannot create an unbounded local loop. This
     * error never represents successful expiration before the deadline. */
    return fail(EIO);
}
int socket(int domain, int type, int protocol)
{
    if (domain != AF_UNIX)
        return fail(EAFNOSUPPORT);
    if (protocol)
        return fail(EPROTONOSUPPORT);
    if ((type & ~(SOCK_NONBLOCK | SOCK_CLOEXEC)) != SOCK_STREAM ||
        !(type & SOCK_NONBLOCK))
        return fail(EOPNOTSUPP);
    struct aesp_context *c = context();
    if (!c)
        return -1;
    int fd = available(c, 0);
    if (fd < 0)
        return fail(EMFILE);
    struct aesp_reply out = {0};
    if (call(c, AESP_SOCKET, 0, NULL, 0, &out))
        return -1;
    c->slots[fd] = (struct aesp_slot){out.handles[0], !!(type & SOCK_CLOEXEC)};
    return fd;
}
static int address(int fd, const struct sockaddr *addr, socklen_t length,
                   unsigned op)
{
    if (!addr || length < offsetof(struct sockaddr_un, sun_path) + 4 ||
        length > sizeof(struct sockaddr_un))
        return fail(EINVAL);
    const struct sockaddr_un *un = (const struct sockaddr_un *)addr;
    if (un->sun_family != AF_UNIX)
        return fail(EAFNOSUPPORT);
    /* The owner selects this private namespace; the name grants no access. */
    if (un->sun_path[0] != 'x' || un->sun_path[1] != '1' ||
        un->sun_path[2] != '1' || un->sun_path[3])
        return fail(EACCES);
    struct aesp_context *c = context();
    if (!c)
        return -1;
    if (!valid(c, fd))
        return fail(EBADF);
    char name[3] = {'x', '1', '1'};
    struct aesp_reply out = {0};
    return call(c, op, c->slots[fd].handle, name, 3, &out);
}
int bind(int fd, const struct sockaddr *addr, socklen_t n)
{
    return address(fd, addr, n, AESP_BIND);
}
int connect(int fd, const struct sockaddr *addr, socklen_t n)
{
    return address(fd, addr, n, AESP_CONNECT);
}
int listen(int fd, int backlog)
{
    if (backlog != 1)
        return fail(EOPNOTSUPP);
    struct aesp_context *c = context();
    if (!c)
        return -1;
    if (!valid(c, fd))
        return fail(EBADF);
    struct aesp_reply out = {0};
    return call(c, AESP_LISTEN, c->slots[fd].handle, NULL, 0, &out);
}
int accept(int fd, struct sockaddr *addr, socklen_t *length)
{
    if (addr || length)
        return fail(EOPNOTSUPP);
    struct aesp_context *c = context();
    if (!c)
        return -1;
    if (!valid(c, fd))
        return fail(EBADF);
    int target = available(c, 0);
    if (target < 0)
        return fail(EMFILE);
    struct aesp_reply out = {0};
    if (call(c, AESP_ACCEPT, c->slots[fd].handle, NULL, 0, &out))
        return -1;
    c->slots[target] = (struct aesp_slot){out.handles[0], 0};
    return target;
}

int aesp_readable_bytes(int fd)
{
    struct aesp_context *c = context();
    if (!c)
        return -1;
    if (!valid(c, fd))
        return fail(EBADF);
    struct aesp_reply out = {0};
    if (call(c, AESP_BYTES, c->slots[fd].handle, 0, 0, &out))
        return -1;
    if (out.count > 32)
        return fail(EIO);
    return (int)out.count;
}
