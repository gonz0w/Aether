/* SPDX-License-Identifier: BSD-2-Clause */
#ifdef AEFD_DESKTOP
#define _POSIX_C_SOURCE 200809L
#include "fd-libc.h"
#include "aether_desktop_socket.h"
#include <errno.h>
#include <limits.h>
#include <sys/uio.h>
#include <unistd.h>

long __wrap___aether_io(unsigned long, unsigned long, unsigned long,
                        unsigned long);
ssize_t __wrap_read(int, void *, size_t);
ssize_t __wrap_write(int, const void *, size_t);
int __wrap_close(int);
ssize_t __wrap_readv(int, const struct iovec *, int);
ssize_t __wrap_writev(int, const struct iovec *, int);

/* Match the pinned musl vector ceiling, bounding validation before I/O. */
enum { desktop_iov_max = 1024 };
_Static_assert(sizeof(unsigned long) == sizeof(uintptr_t) && sizeof(long) == 8,
               "native desktop I/O requires the selected64-bit ABI");

static int valid_range(const void *pointer, size_t length)
{
    uintptr_t start = (uintptr_t)pointer;
    return !length || (start && length <= UINTPTR_MAX - start);
}

static ssize_t finish(long result, size_t limit, int saved)
{
    if (result < 0) {
        errno = result >= -4095 ? (int)-result : EIO;
        return -1;
    }
    if ((unsigned long)result > limit) {
        errno = EIO;
        return -1;
    }
    errno = saved;
    return (ssize_t)result;
}

static ssize_t transfer(unsigned long op, int fd, const void *buffer,
                        size_t length)
{
    int saved = errno;
    if (length > (size_t)SSIZE_MAX) {
        errno = EINVAL;
        return -1;
    }
    if (!valid_range(buffer, length)) {
        errno = EFAULT;
        return -1;
    }
    size_t bounded = length > AEFD_READ_MAX ? AEFD_READ_MAX : length;
    long result = __wrap___aether_io(op, (unsigned long)fd,
                                     (unsigned long)(uintptr_t)buffer, bounded);
    return finish(result, bounded, saved);
}

ssize_t __wrap_read(int fd, void *buffer, size_t length)
{
    return fd >= 16 ? aether_desktop_socket_read(fd, buffer, length) :
                      transfer(0, fd, buffer, length);
}

ssize_t __wrap_write(int fd, const void *buffer, size_t length)
{
    return fd >= 16 ? aether_desktop_socket_write(fd, buffer, length) :
                      transfer(1, fd, buffer, length);
}

int __wrap_close(int fd)
{
    int saved = errno;
    if (fd >= 16)
        return aether_desktop_socket_close(fd);
    long result = __wrap___aether_io(3, (unsigned long)fd, 0, 0);
    return (int)finish(result, 0, saved);
}

static ssize_t vector_transfer(unsigned long op, int fd,
                               const struct iovec *parts, int count)
{
    if (count < 0 || count > desktop_iov_max) {
        errno = EINVAL;
        return -1;
    }
    if (!valid_range(parts, (size_t)count * sizeof(*parts))) {
        errno = EFAULT;
        return -1;
    }
    size_t total = 0;
    int first = -1;
    for (int i = 0; i < count; ++i) {
        if (parts[i].iov_len > (size_t)SSIZE_MAX - total) {
            errno = EINVAL;
            return -1;
        }
        if (!valid_range(parts[i].iov_base, parts[i].iov_len)) {
            errno = EFAULT;
            return -1;
        }
        total += parts[i].iov_len;
        if (first < 0 && parts[i].iov_len)
            first = i;
    }
    /* One confirmed prefix is valid for these nonblocking streams. Never
     * retry or touch a second vector after EOF, partial progress or failure.
     * Even an empty request visits the authenticated context for fd checks. */
    void *data = first < 0 ? NULL : parts[first].iov_base;
    size_t length = first < 0 ? 0 : parts[first].iov_len;
    return op ? __wrap_write(fd, data, length) : __wrap_read(fd, data, length);
}

ssize_t __wrap_readv(int fd, const struct iovec *parts, int count)
{
    return vector_transfer(0, fd, parts, count);
}

ssize_t __wrap_writev(int fd, const struct iovec *parts, int count)
{
    return vector_transfer(1, fd, parts, count);
}
#endif
