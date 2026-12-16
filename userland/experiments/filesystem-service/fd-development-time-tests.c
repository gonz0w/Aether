/* SPDX-License-Identifier: BSD-2-Clause */
#define _POSIX_C_SOURCE 200809L
#include "fd-client.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <time.h>

static unsigned char response[128], request[64];
static size_t received, sent, response_bytes;
static unsigned closes;
#ifdef AEFD_TIME_PROVIDER_TEST
#include "fd-startup.h"
#include "fd-development-time.c"
#define clock_gettime __wrap_clock_gettime
#define time aefd_test_time
#define gettimeofday aefd_test_gettimeofday
#include "../native-utc/wrappers.c"
#undef clock_gettime
#undef time
#undef gettimeofday
static struct aefd_startup startup;
#define workspace (startup.context.workspace)
static unsigned entered, left, fallback;
static int64_t enter_error;
int __real_gettimeofday(struct timeval *restrict out, void *restrict timezone)
{
    return aefd_test_gettimeofday(out, timezone);
}
struct aefd_startup *aefd_shell_external_startup(void) { return &startup; }
int64_t aefd_native_enter(struct aefd_native *native)
{
    assert(native == &startup.context.native);
    ++entered;
    if (enter_error)
        return enter_error;
    if (native->active || native->busy)
        return -EBUSY;
    native->active = 1;
    return 0;
}
void aefd_native_leave(struct aefd_native *native)
{
    assert(native == &startup.context.native && native->active);
    native->active = 0;
    ++left;
}
int __real_clock_gettime(clockid_t id, struct timespec *out)
{
    assert(id != CLOCK_REALTIME);
    ++fallback;
    if (id == CLOCK_MONOTONIC) {
        *out = (struct timespec){99, 88};
        return 0;
    }
    errno = EINVAL;
    return -1;
}
#else
static unsigned char workspace[AEFD_READ_MAX];
#endif

static int64_t read_frame(void *context, unsigned char *out, size_t count)
{
    (void)context;
    if (count > response_bytes - received)
        return -5;
    memcpy(out, response + received, count);
    received += count;
    return (int64_t)count;
}
static int64_t write_frame(void *context, const unsigned char *input, size_t count)
{
    (void)context;
    assert(sent + count <= sizeof(request));
    memcpy(request + sent, input, count);
    sent += count;
    return (int64_t)count;
}
static int wait_frame(void *context, int writing)
{
    (void)context;
    (void)writing;
    return -1;
}
static struct aefd_close_result close_frame(void *context)
{
    (void)context;
    ++closes;
    return (struct aefd_close_result){0, 0};
}
static void setup(struct aefd_client *client)
{
    received = sent = closes = 0;
    response_bytes = sizeof(response);
    memset(response, 0, sizeof(response));
    memset(request, 0, sizeof(request));
    memcpy(response, AEFD_MAGIC, 8);
    aefd_put(response, 2, 7);
    aefd_put(response, 3, 1);
    aefd_put(response, 5, 16);
    aefd_put(response + 64, 0, 1791290040);
    aefd_put(response + 64, 1, 123456789);
    struct aefd_io io = {NULL, read_frame, write_frame, wait_frame, close_frame};
    assert(aefd_client_init(client, io, workspace, 7));
}
#ifdef AEFD_DEVELOPMENT_TIME
static void transport_cases(void)
{
    struct aefd_client client;
    const uint64_t args[4] = {0};
    for (unsigned which = 0; which < 14; ++which) {
        setup(&client);
        if (which == 0) response[0] ^= 1;
        if (which == 1) aefd_put(response, 2, 8);
        if (which == 2) aefd_put(response, 3, 2);
        if (which == 3) aefd_put(response, 4, 1);
        if (which == 4) aefd_put(response, 5, 15);
        if (which == 5) aefd_put(response, 5, 17);
        if (which == 6) aefd_put(response, 6, 1);
        if (which == 7) response[80] = 1;
        if (which == 8) aefd_put(response + 64, 0, UINT64_C(1) << 63);
        if (which == 9) aefd_put(response + 64, 1, UINT64_C(1000000000));
        if (which == 10) response_bytes = 64;
        if (which == 11) aefd_put(response, 1, (uint64_t)(int64_t)-61);
        if (which == 12) aefd_put(response, 1, (uint64_t)(int64_t)-2147483648);
        if (which == 13) aefd_put(response + 64, 0, UINT64_MAX);
        struct aefd_reply reply = {-99, 99, 99};
        assert(aefd_client_exchange(&client, 27, args, NULL, 0, &reply) == -1);
        assert(reply.status == -99 && reply.result == 99 && reply.body == 99);
        assert(closes == 1 && !client.live && client.sequence == 1);
        for (size_t i = 0; i < sizeof(workspace); ++i)
            assert(!workspace[i]);
    }
    for (unsigned which = 0; which < 6; ++which) {
        setup(&client);
        uint64_t invalid[4] = {0};
        if (which < 4) invalid[which] = 1;
        struct aefd_reply reply = {-99, 99, 99};
        assert(aefd_client_exchange(&client, 27, invalid,
               which == 4 ? (const unsigned char *)"x" : NULL,
               which == 5 ? 1 : 0, &reply) == 0);
        assert(!sent && !received && !closes && client.live);
        assert(reply.status == -99 && reply.result == 99 && reply.body == 99);
    }
    setup(&client);
    aefd_put(response + 64, 0, INT64_MAX);
    aefd_put(response + 64, 1, 999999999);
    struct aefd_reply reply;
    assert(aefd_client_exchange(&client, 27, args, NULL, 0, &reply) == 1);
    assert(aefd_word(workspace, 0) == INT64_MAX &&
           aefd_word(workspace, 1) == 999999999);
    setup(&client);
    aefd_put(response, 1, (uint64_t)(int64_t)-61);
    aefd_put(response, 5, 0);
    response_bytes = 64;
    assert(aefd_client_exchange(&client, 27, args, NULL, 0, &reply) == 1);
    assert(reply.status == -61 && !reply.result && !reply.body);
    assert(client.live && client.sequence == 2 && !closes);
}
#endif
#ifdef AEFD_TIME_PROVIDER_TEST
static void provider_setup(void)
{
    memset(&startup, 0, sizeof(startup));
    entered = left = fallback = 0;
    enter_error = 0;
    startup.phase = 2;
    startup.context.state = 1;
    setup(&startup.context.client);
}
static void provider_cases(void)
{
    struct timespec observed = {55, 66};
    provider_setup();
    errno = 73;
    assert(!__wrap_clock_gettime(CLOCK_REALTIME, &observed));
    assert(observed.tv_sec == 1791290040 && observed.tv_nsec == 123456789);
    assert(errno == 73 && entered == 1 && left == 1 && !fallback);
    provider_setup();
    time_t when = 45;
    errno = 73;
    assert(aefd_test_time(&when) == 1791290040 && when == 1791290040);
    assert(errno == 73 && entered == 1 && left == 1);
    provider_setup();
    struct timeval tv = {55, 66};
    errno = 73;
    assert(!aefd_test_gettimeofday(&tv, NULL));
    assert(tv.tv_sec == 1791290040 && tv.tv_usec == 123456 && errno == 73);
    provider_setup();
    errno = 73;
    assert(!__wrap___clock_gettime(CLOCK_REALTIME, &observed));
    assert(errno == 73 && entered == 1);
    provider_setup();
    errno = 73;
    assert(!__wrap_clock_gettime(CLOCK_MONOTONIC, &observed));
    assert(observed.tv_sec == 99 && observed.tv_nsec == 88 && errno == 73);
    assert(fallback == 1 && entered == 0 && sent == 0);
    observed = (struct timespec){55, 66};
    assert(__wrap_clock_gettime((clockid_t)-1, &observed) == -1 && errno == EINVAL);
    assert(observed.tv_sec == 55 && observed.tv_nsec == 66 && !sent);
    provider_setup();
    assert(__wrap_clock_gettime(CLOCK_REALTIME, NULL) == -1 && errno == EFAULT);
    assert(!entered && !sent);
    for (unsigned which = 0; which < 6; ++which) {
        provider_setup();
        if (which == 0) startup.phase = 0;
        if (which == 1) startup.context.state = 0;
        if (which == 2) startup.context.client.live = 0;
        if (which == 3) enter_error = -EAGAIN;
        if (which == 4) startup.context.native.active = 1;
        if (which == 5) startup.context.native.busy = 1;
        observed = (struct timespec){55, 66};
        assert(__wrap_clock_gettime(CLOCK_REALTIME, &observed) == -1);
        assert(observed.tv_sec == 55 && observed.tv_nsec == 66 && !sent && !left);
    }
    provider_setup();
    aefd_put(response, 1, (uint64_t)(int64_t)-61);
    aefd_put(response, 5, 0);
    response_bytes = 64;
    when = 45;
    assert(aefd_test_time(&when) == (time_t)-1 && errno == 61 && when == 45);
    assert(startup.context.client.live && entered == 1 && left == 1);
    provider_setup();
    aefd_put(response, 1, (uint64_t)(int64_t)-61);
    aefd_put(response, 5, 0);
    response_bytes = 64;
    tv = (struct timeval){55, 66};
    assert(aefd_test_gettimeofday(&tv, NULL) == -1 && errno == 61);
    assert(tv.tv_sec == 55 && tv.tv_usec == 66);
    provider_setup();
    when = 45;
    errno = 73;
    assert(!__wrap_gettimeofday(&tv, &when) && when == 45 && errno == 73);
    assert(tv.tv_sec == 1791290040 && tv.tv_usec == 123456);
    assert(entered == 1 && left == 1);
    provider_setup();
    aefd_put(response + 64, 1, UINT64_C(1000000000));
    observed = (struct timespec){55, 66};
    assert(__wrap_clock_gettime(CLOCK_REALTIME, &observed) == -1 && errno == EIO);
    assert(observed.tv_sec == 55 && observed.tv_nsec == 66);
    assert(!startup.context.client.live && entered == 1 && left == 1 && closes == 1);
}
#endif
int main(void)
{
    struct aefd_client client;
    struct aefd_reply reply = {-99, 99, 99};
    const uint64_t args[4] = {0};
    setup(&client);
#ifdef AEFD_DEVELOPMENT_TIME
    assert(aefd_client_exchange(&client, 27, args, NULL, 0, &reply) == 1);
    assert(reply.status == 0 && reply.result == 0 && reply.body == 16);
    assert(aefd_word(workspace, 0) == 1791290040 &&
           aefd_word(workspace, 1) == 123456789);
    assert(aefd_word(request, 1) == 27 && sent == 64 && received == 128);
    assert(client.sequence == 2 && client.live && !closes);
#else
    assert(aefd_client_exchange(&client, 27, args, NULL, 0, &reply) != 1);
    assert(!sent && !received && !closes && client.live);
#endif
#ifdef AEFD_TIME_PROVIDER_TEST
    provider_cases();
#endif
#ifdef AEFD_DEVELOPMENT_TIME
    transport_cases();
#endif
    puts("development time transport controls passed");
    return 0;
}
