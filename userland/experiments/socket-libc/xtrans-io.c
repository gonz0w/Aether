/* SPDX-License-Identifier: BSD-2-Clause */
/* The conventional Xtrans names describe a private owner namespace only. */
#include "socket-libc.h"
#include <errno.h>
#include <stdarg.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
static const char directory[] = "/tmp/.X11-unix";
static const char path[] = "/tmp/.X11-unix/X0";
static int listener = -1;
extern int __real_socket(int, int, int);
extern int __real_bind(int, const struct sockaddr *, socklen_t);
extern int __real_listen(int, int);
extern int __real_accept(int, struct sockaddr *, socklen_t *);
extern int __real_close(int);
extern int __real_poll(struct pollfd *, nfds_t, int);
static int fail(int e)
{
    errno = e;
    return -1;
}
int __wrap_socket(int domain, int type, int protocol)
{
    if (domain != AF_UNIX)
        return fail(EAFNOSUPPORT);
    return __real_socket(domain, type | SOCK_NONBLOCK, protocol);
}
int __wrap_bind(int fd, const struct sockaddr *addr, socklen_t length)
{
    size_t prefix = offsetof(struct sockaddr_un, sun_path),
           size = sizeof(path) - 1;
    if (!addr || length < prefix + size || length > sizeof(struct sockaddr_un))
        return fail(EINVAL);
    const struct sockaddr_un *un = (const struct sockaddr_un *)addr;
    if (un->sun_family != AF_UNIX || memcmp(un->sun_path, path, size))
        return fail(EACCES);
    for (size_t i = prefix + size; i < length; ++i)
        if (((const unsigned char *)addr)[i])
            return fail(EACCES);
    struct sockaddr_un local = {.sun_family = AF_UNIX, .sun_path = "x11"};
    int result = __real_bind(fd, (struct sockaddr *)&local, sizeof local);
    if (!result)
        listener = fd;
    return result;
}
int __wrap_listen(int fd, int backlog)
{
    if (backlog < 1)
        return fail(EINVAL);
    return __real_listen(fd, 1);
}
static int address(int fd, struct sockaddr *addr, socklen_t *length)
{
    if (fcntl(fd, F_GETFD) < 0)
        return -1;
    if (!addr || !length)
        return fail(EFAULT);
    struct sockaddr_un local = {.sun_family = AF_UNIX,
                                .sun_path = "/tmp/.X11-unix/X0"};
    size_t size = *length < sizeof local ? *length : sizeof local;
    memcpy(addr, &local, size);
    *length = sizeof local;
    return 0;
}
int __wrap_accept(int fd, struct sockaddr *addr, socklen_t *length)
{
    if (addr && !length)
        return fail(EFAULT);
    int peer = __real_accept(fd, NULL, NULL);
    if (peer >= 0 && addr && address(peer, addr, length)) {
        __real_close(peer);
        return -1;
    }
    return peer;
}
int __wrap_getsockname(int fd, struct sockaddr *a, socklen_t *n)
{
    return address(fd, a, n);
}
int __wrap_getpeername(int fd, struct sockaddr *a, socklen_t *n)
{
    return address(fd, a, n);
}
int __wrap_close(int fd)
{
    int result = __real_close(fd);
    if (!result && fd == listener)
        listener = -1;
    return result;
}
int __wrap_poll(struct pollfd *fds, nfds_t count, int timeout)
{
    return __real_poll(fds, count,
                       timeout < 0 || timeout > 100 ? 100 : timeout);
}
int __wrap_ioctl(int fd, unsigned long op, ...)
{
    if (op != FIONREAD)
        return fail(EOPNOTSUPP);
    va_list ap;
    va_start(ap, op);
    int *out = va_arg(ap, int *);
    va_end(ap);
    if (!out)
        return fail(EFAULT);
    int n = aesp_readable_bytes(fd);
    if (n < 0)
        return -1;
    *out = n;
    return 0;
}
int __wrap_shutdown(int fd, int how)
{
    (void)fd;
    (void)how;
    return fail(EOPNOTSUPP);
}
int __wrap_setsockopt(int fd, int level, int option, const void *value,
                      socklen_t n)
{
    (void)fd;
    (void)level;
    (void)option;
    (void)value;
    (void)n;
    return fail(EOPNOTSUPP);
}
static int metadata(const char *name, struct stat *out)
{
    if (!name || !out)
        return fail(EFAULT);
    if (!strcmp(name, directory)) {
        memset(out, 0, sizeof *out);
        out->st_mode = S_IFDIR | 01777;
        out->st_nlink = 1;
        return 0;
    }
    if (!strcmp(name, path) && listener >= 0) {
        memset(out, 0, sizeof *out);
        out->st_mode = S_IFSOCK | 0600;
        out->st_nlink = 1;
        return 0;
    }
    return fail(ENOENT);
}
int __wrap_stat(const char *p, struct stat *s) { return metadata(p, s); }
int __wrap_lstat(const char *p, struct stat *s) { return metadata(p, s); }
int __wrap_mkdir(const char *p, mode_t mode)
{
    (void)mode;
    if (p && !strcmp(p, directory))
        return fail(EEXIST);
    return fail(EACCES);
}
int __wrap_unlink(const char *p)
{
    if (p && !strcmp(p, path))
        return fail(listener < 0 ? ENOENT : EBUSY);
    return fail(EACCES);
}
int __wrap_access(const char *p, int mode)
{
    struct stat s;
    if (mode & ~(R_OK | W_OK | X_OK))
        return fail(EINVAL);
    return metadata(p, &s);
}
