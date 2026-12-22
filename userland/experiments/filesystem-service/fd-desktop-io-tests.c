/* SPDX-License-Identifier: BSD-2-Clause */
#define _POSIX_C_SOURCE 200809L
#include "fd-libc.h"
#include "aether_desktop_socket.h"
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <sys/uio.h>
#include <unistd.h>

long __wrap___aether_io(unsigned long, unsigned long, unsigned long,
                        unsigned long);
ssize_t __wrap_read(int, void *, size_t);
ssize_t __wrap_write(int, const void *, size_t);
int __wrap_close(int);
ssize_t __wrap_readv(int, const struct iovec *, int);
ssize_t __wrap_writev(int, const struct iovec *, int);
static unsigned calls;
static unsigned long expected_op, expected_fd, expected_count;
static void *expected_buffer;
static long outcome;

ssize_t aether_desktop_socket_read(int fd, void *buf, size_t len)
{
    assert(fd >= 16);
    return __wrap___aether_io(0, fd, (uintptr_t)buf, len);
}
ssize_t aether_desktop_socket_write(int fd, const void *buf, size_t len)
{
    assert(fd >= 16);
    return __wrap___aether_io(1, fd, (uintptr_t)buf, len);
}
int aether_desktop_socket_close(int fd)
{
    assert(fd >= 16);
    return __wrap___aether_io(3, fd, 0, 0);
}

long __wrap___aether_io(unsigned long op, unsigned long fd,
                        unsigned long pointer, unsigned long count)
{
    assert(op == expected_op && fd == expected_fd &&
           pointer == (unsigned long)(uintptr_t)expected_buffer &&
           count == expected_count);
    ++calls;
    errno = EINTR;
    if (!op && outcome > 0 && (unsigned long)outcome <= count)
        memset((void *)(uintptr_t)pointer, 'R', (size_t)outcome);
    return outcome;
}

static void expect(unsigned long op, int fd, void *buffer, size_t count,
                   long result)
{
    expected_op = op;
    expected_fd = (unsigned long)fd;
    expected_buffer = buffer;
    expected_count = count;
    outcome = result;
    calls = 0;
    errno = ERANGE;
}

int main(void)
{
    unsigned char a[8] = {0}, b[8] = {0};
    expect(0, 4, a, sizeof a, 3);
    assert(__wrap_read(4, a, sizeof a) == 3 && calls == 1 && errno == ERANGE);
    assert(!memcmp(a, "RRR", 3) && !a[3]);
    expect(1, 5, b, sizeof b, 2);
    assert(__wrap_write(5, b, sizeof b) == 2 && calls == 1 && errno == ERANGE);
    expect(3, 5, NULL, 0, 0);
    assert(!__wrap_close(5) && calls == 1 && errno == ERANGE);
    expect(3, -1, NULL, 0, -EBADF);
    assert(__wrap_close(-1) == -1 && calls == 1 && errno == EBADF);
    expect(0, 4, a, sizeof a, -EAGAIN);
    assert(__wrap_read(4, a, sizeof a) == -1 && calls == 1 && errno == EAGAIN);
    expect(1, 5, b, sizeof b, -EPIPE);
    assert(__wrap_write(5, b, sizeof b) == -1 && calls == 1 && errno == EPIPE);
    expect(0, 4, a, sizeof a, 0);
    assert(!__wrap_read(4, a, sizeof a) && calls == 1 && errno == ERANGE);
    expect(0, 4, NULL, 0, 0);
    assert(!__wrap_read(4, NULL, 0) && calls == 1 && errno == ERANGE);
    static unsigned char large[AEFD_READ_MAX + 1];
    expect(1, 5, large, AEFD_READ_MAX, 16);
    assert(__wrap_write(5, large, sizeof large) == 16 && calls == 1 &&
           errno == ERANGE);
    expect(0, 4, a, sizeof a, -5000);
    assert(__wrap_read(4, a, sizeof a) == -1 && calls == 1 && errno == EIO);
    expect(1, 5, b, sizeof b, 9);
    assert(__wrap_write(5, b, sizeof b) == -1 && calls == 1 && errno == EIO);
    expect(3, 5, NULL, 0, 1);
    assert(__wrap_close(5) == -1 && calls == 1 && errno == EIO);
    calls = 0;
    assert(__wrap_read(4, NULL, 1) == -1 && !calls && errno == EFAULT);
    assert(__wrap_write(5, a, (size_t)SSIZE_MAX + 1) == -1 && !calls &&
           errno == EINVAL);
    assert(__wrap_read(4, (void *)(UINTPTR_MAX - 1), 8) == -1 && !calls &&
           errno == EFAULT);

    struct iovec parts[3] = {{NULL, 0}, {a, sizeof a}, {b, sizeof b}};
    memset(a, 0, sizeof a);
    expect(0, 4, a, sizeof a, 3);
    assert(__wrap_readv(4, parts, 3) == 3 && calls == 1 && errno == ERANGE);
    assert(!memcmp(a, "RRR", 3) && !a[3] && !b[0]);
    expect(1, 5, a, sizeof a, 8);
    assert(__wrap_writev(5, parts, 3) == 8 && calls == 1 && errno == ERANGE);
    expect(0, 4, a, sizeof a, -EAGAIN);
    assert(__wrap_readv(4, parts, 3) == -1 && calls == 1 && errno == EAGAIN);
    expect(1, 5, a, sizeof a, -EPIPE);
    assert(__wrap_writev(5, parts, 3) == -1 && calls == 1 && errno == EPIPE);
    expect(0, -1, NULL, 0, -EBADF);
    assert(__wrap_readv(-1, NULL, 0) == -1 && calls == 1 && errno == EBADF);
    expect(1, 5, NULL, 0, 0);
    assert(!__wrap_writev(5, parts, 1) && calls == 1 && errno == ERANGE);
    calls = 0;
    assert(__wrap_readv(4, parts, -1) == -1 && !calls && errno == EINVAL);
    assert(__wrap_writev(5, parts, 1025) == -1 && !calls && errno == EINVAL);
    assert(__wrap_readv(4, NULL, 1) == -1 && !calls && errno == EFAULT);
    assert(__wrap_writev(5, (void *)(UINTPTR_MAX - 1), 2) == -1 && !calls &&
           errno == EFAULT);
    parts[2] = (struct iovec){NULL, 1};
    assert(__wrap_readv(4, parts, 3) == -1 && !calls && errno == EFAULT);
    parts[2] = (struct iovec){(void *)(UINTPTR_MAX - 1), 8};
    assert(__wrap_writev(5, parts, 3) == -1 && !calls && errno == EFAULT);
    parts[1] = (struct iovec){a, (size_t)SSIZE_MAX};
    parts[2] = (struct iovec){b, 1};
    assert(__wrap_readv(4, parts, 3) == -1 && !calls && errno == EINVAL);
    struct iovec many[1024] = {{0}};
    many[1023] = (struct iovec){b, sizeof b};
    expect(1, 5, b, sizeof b, 2);
    assert(__wrap_writev(5, many, 1024) == 2 && calls == 1 && errno == ERANGE);
    puts("desktop scalar and vectored I/O checks pass");
    return 0;
}
