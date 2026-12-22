/* SPDX-License-Identifier: BSD-2-Clause */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include <sys/types.h>
#include <sys/time.h>
#include <sys/resource.h>
#include <unistd.h>
#include "../../../user/native-memory/adapter.h"
#include "embedded-keymap.h"
extern unsigned long aesp_clock_token;
int dix_main(int, char **, char **);
extern char **environ;
static _Thread_local volatile unsigned tls_word = 17;
void aether_stage(unsigned stage)
{
    if (tls_word != 17)
        __builtin_trap();
    (void)memtrap(0x28015, stage, 0, 0, 0);
}
FILE *aether_open_keymap(void)
{
    aether_stage(110);
    return fmemopen((void *)aether_keymap, sizeof aether_keymap, "rb");
}
int main(void)
{
    aether_stage(101);
    char *argv[] = {"Xvfb",   ":0",        "-screen",     "0",   "320x240x24",
                    "-fp",    "built-ins", "-nolisten",   "tcp", "-listen",
                    "unix",   "-ac",       "-maxclients", "64",  "-noreset",
                    "-audit", "0",         NULL};
    char *env[] = {"HOME=/", "XKB_CONFIG_ROOT=/usr/share/X11/xkb", NULL};
    environ = env;
    aether_stage(102);
    return dix_main((int)(sizeof argv / sizeof argv[0]) - 1, argv, env);
}
int __wrap_clock_gettime(clockid_t clock, struct timespec *out)
{
    if (clock != CLOCK_MONOTONIC || !out) {
        errno = EINVAL;
        return -1;
    }
    long n = memtrap(0x28013, aesp_clock_token, 0, 0, 0);
    if (n < 0) {
        errno = (int)-n;
        return -1;
    }
    out->tv_sec = n / 1000000000;
    out->tv_nsec = n % 1000000000;
    return 0;
}
int __wrap_gettimeofday(struct timeval *out, void *zone)
{
    (void)out;
    (void)zone;
    errno = ENOSYS;
    return -1;
}
int __wrap_getrlimit(int resource, struct rlimit *out)
{
    if (!out) {
        errno = EINVAL;
        return -1;
    }
    if (resource == RLIMIT_NOFILE)
        *out = (struct rlimit){16, 16};
    else if (resource == RLIMIT_DATA)
        *out = (struct rlimit){1048576, 1048576};
    else if (resource == RLIMIT_STACK)
        *out = (struct rlimit){49152, 49152};
    else {
        errno = EINVAL;
        return -1;
    }
    return 0;
}
int __wrap_setrlimit(int resource, const struct rlimit *limit)
{
    struct rlimit actual;
    if (!limit || __wrap_getrlimit(resource, &actual))
        return -1;
    if (limit->rlim_cur != actual.rlim_cur ||
        limit->rlim_max != actual.rlim_max) {
        errno = EPERM;
        return -1;
    }
    return 0;
}
#include <sys/uio.h>
#include <limits.h>
ssize_t __real_write(int, const void *, size_t);
ssize_t __real_writev(int, const struct iovec *, int);
ssize_t __wrap_write(int fd, const void *p, size_t n)
{
    if (fd != 1 && fd != 2)
        return __real_write(fd, p, n);
    long r = memtrap(0x10001, 1, (uintptr_t)p, n > 16 ? 16 : n, 0);
    if (r < 0) {
        errno = (int)-r;
        return -1;
    }
    return r;
}
ssize_t __wrap_writev(int fd, const struct iovec *v, int count)
{
    if (fd != 1 && fd != 2)
        return __real_writev(fd, v, count);
    if (count < 0 || count > 16) {
        errno = EINVAL;
        return -1;
    }
    size_t done = 0;
    for (int i = 0; i < count; i++) {
        ssize_t n = __wrap_write(fd, v[i].iov_base, v[i].iov_len);
        if (n < 0)
            return done ? (ssize_t)done : -1;
        done += (size_t)n;
        if ((size_t)n < v[i].iov_len)
            break;
    }
    return (ssize_t)done;
}
long aesp_os_io(unsigned long op, unsigned long a, unsigned long b,
                unsigned long c)
{
    if (op == 1) {
        ssize_t n = __wrap_write((int)a, (void *)b, c);
        return n < 0 ? -errno : n;
    }
    if (op == 20) {
        ssize_t n = __wrap_writev((int)a, (void *)b, (int)c);
        return n < 0 ? -errno : n;
    }
    return -38;
}
long __wrap_sysconf(int name)
{
    if (name == _SC_OPEN_MAX)
        return 16;
    if (name == _SC_PAGESIZE)
        return 4096;
    if (name == _SC_NPROCESSORS_ONLN || name == _SC_NPROCESSORS_CONF)
        return 1;
    errno = EINVAL;
    return -1;
}
