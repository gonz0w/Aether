/* SPDX-License-Identifier: BSD-2-Clause */
#define _POSIX_C_SOURCE 200809L
#include "fd-zsh-external.h"
#include "fd-startup.h"
#include "fd-libc.h"
#include <errno.h>
#include <sys/time.h>
#include <time.h>

#ifndef AEFD_DEVELOPMENT_TIME
#error "development time requires an explicitly selected provider"
#endif

int __real_clock_gettime(clockid_t, struct timespec *);
int __real_gettimeofday(struct timeval *restrict, void *restrict);

/* The existing FILE session authenticates the process and map lifetime.
 * This call observes the engine's established UTC without sharing its grant.
 * Caller supplies a live writable output disjoint from private FILE state. */
int __wrap_clock_gettime(clockid_t clock, struct timespec *out)
{
    if (clock != CLOCK_REALTIME)
        return __real_clock_gettime(clock, out);
    int saved = errno;
    if (!out) {
        errno = EFAULT;
        return -1;
    }
    struct aefd_startup *boot = aefd_shell_external_startup();
    int64_t status = -EBADF;
    struct timespec value;
    if (boot && boot->phase == 2 && boot->context.state == 1 &&
        boot->context.client.live) {
        status = aefd_native_enter(&boot->context.native);
        if (!status) {
            const uint64_t args[4] = {0};
            struct aefd_reply reply;
            int complete = aefd_client_exchange(&boot->context.client, 27,
                                                args, NULL, 0, &reply);
            status = complete == 1 ? reply.status : -EIO;
            if (!status) {
                value.tv_sec = (time_t)aefd_word(boot->context.workspace, 0);
                value.tv_nsec = (long)aefd_word(boot->context.workspace, 1);
            }
            aefd_native_leave(&boot->context.native);
        }
    }
    if (status) {
        errno = status >= -4095 && status < 0 ? (int)-status : EIO;
        return -1;
    }
    *out = value;
    errno = saved;
    return 0;
}

/* The pinned musl time/gettimeofday bodies call this internal spelling. */
int __wrap___clock_gettime(clockid_t clock, struct timespec *out)
{
    return __wrap_clock_gettime(clock, out);
}

/* Preserve musl's ignored legacy timezone argument. Zsh supplies a non-null
 * dummy during startup; calendar interpretation stays in the existing UTC
 * owner and no timezone object is read or written. */
int __wrap_gettimeofday(struct timeval *restrict out, void *restrict timezone)
{
    (void)timezone;
    return __real_gettimeofday(out, NULL);
}
