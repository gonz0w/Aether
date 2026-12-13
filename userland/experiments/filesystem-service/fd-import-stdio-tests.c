/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual adapter/context/session/FILE codec and pinned musl write loop. Native
 * mask and transport completion leaves are controlled; no guest or backend. */
#define _POSIX_C_SOURCE 200809L
#include "fd-startup.h"
#include "fd-zsh-external.h"
#include <assert.h>
#include <errno.h>
#include <limits.h>
extern int printf(const char *, ...);
static struct aefd_startup startup;
static unsigned char request[4160], reply[64], captured[32768];
static size_t sent, received, used, requested[128];
static unsigned calls, file_calls, stream_calls, enters, leaves, closes;
static int64_t outcome;
static int unknown, enter_change, leave_change, reenter, fail_enter;
static struct iovec *enter_parts;
static unsigned alter_parts;
static unsigned fault_at;
static int64_t fault;
int live(void)
{
    return startup.context.state == 1 && startup.context.client.live;
}
long __aether_io(unsigned long op, unsigned long fd, unsigned long pointer,
                 unsigned long n)
{
    assert(op == 1 && n <= 16);
    return aefd_context_write(&startup.context, (int)fd,
                              (const unsigned char *)pointer, n);
}
#include "query-stdio-adapter-functions.inc"
typedef struct {
    unsigned char *wbase, *wpos, *wend, *buf;
    size_t buf_size;
    int fd, flags;
} FILE;
#define F_ERR 32
#include "query-musl-write-function.inc"
static const unsigned char descriptor[] =
    "format=local-native-directory-v1\n"
    "record_sha256="
    "329ad3e319a816b09e0fb36f7573a1e03fa5f62e930da607e73db7ab0edd5738\n"
    "target_sha256="
    "1a42fd0cc7e5c8e55fb60f7eaef8631e6164c26986ca5a0e13678d61c000e243\n"
    "modes_sha256="
    "78217af370025d899ee11bcc9c1d510ca88b502e386fd689edc87d636cd7004c\n"
    "dependencies_sha256="
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855\n"
    "authenticity=not-proven\nservice_activation=unsupported\n";
static const unsigned char target[] =
    "format=aether-native-target-v1\ntarget=x86_64-aether\nruntime=aether-"
    "native-v1\n"
    "source_sha256="
    "257dc3ebecc91aa28d2f6819d27507591331e9256e436c9bcbb1a0f2c740a57e\n"
    "tools_sha256="
    "4bd94b376c12aad121c51017966ce3da35c5aa0a18bd209c28acb5c695ce7dd5\n"
    "modes=recorded-0000-0777\n";
static size_t accepted(size_t n)
{
    assert(calls < 128);
    if (fault_at && calls + 1 == fault_at)
        outcome = fault;
    requested[calls++] = n;
    return outcome < 0 ? 0 : (uint64_t)outcome < n ? (size_t)outcome : n;
}
static void append(const unsigned char *bytes, size_t n)
{
    assert(n <= sizeof captured - used);
    memcpy(captured + used, bytes, n);
    used += n;
}
static int64_t send_frame(void *unused, const unsigned char *bytes, size_t n)
{
    (void)unused;
    assert(startup.context.native.active && n <= sizeof request - sent);
    memcpy(request + sent, bytes, n);
    sent += n;
    if (sent >= 64 && sent == 64 + ((aefd_word(request, 5) + 63) / 64) * 64) {
        assert(aefd_word(request, 1) == 17 && aefd_word(request, 4) == 4);
        size_t count = (size_t)aefd_word(request, 5), wrote = accepted(count);
        assert(count <= 4096);
        for (size_t i = 64 + count; i < sent; ++i)
            assert(!request[i]);
        append(request + 64, wrote);
        ++file_calls;
        memset(reply, 0, sizeof reply);
        memcpy(reply, AEFD_MAGIC, 8);
        aefd_put(reply, 1, outcome < 0 ? (uint64_t)outcome : 0);
        aefd_put(reply, 2, aefd_word(request, 2));
        aefd_put(reply, 3, aefd_word(request, 3));
        aefd_put(reply, 4, unknown ? count + 1 : wrote);
        received = 0;
    }
    return (int64_t)n;
}
static int64_t receive_frame(void *unused, unsigned char *bytes, size_t n)
{
    (void)unused;
    assert(received + n <= sizeof reply);
    memcpy(bytes, reply + received, n);
    received += n;
    if (received == sizeof reply)
        sent = 0;
    return (int64_t)n;
}
static int wait_frame(void *unused, int writing)
{
    (void)unused;
    (void)writing;
    assert(!"unexpected transport retry");
    return -5;
}
static struct aefd_close_result close_frame(void *unused)
{
    (void)unused;
    ++closes;
    return (struct aefd_close_result){0, 0};
}
static struct aefd_stream_result stream_write(void *unused, unsigned kind,
                                              unsigned selector,
                                              const unsigned char *bytes,
                                              size_t n)
{
    (void)unused;
    assert(startup.context.native.active && n <= 16);
    assert((kind == AEFD_BIND_PIPE && selector == 3) ||
           (kind == AEFD_BIND_TERMINAL && selector == 1));
    size_t wrote = accepted(n);
    append(bytes, wrote);
    ++stream_calls;
    return (struct aefd_stream_result){!unknown,
                                       outcome < 0 ? outcome : (int64_t)wrote};
}
int64_t aefd_native_enter(struct aefd_native *native)
{
    assert(native == &startup.context.native && !native->active);
    ++enters;
    if (fail_enter)
        return -5;
    native->active = 1;
    if (enter_parts) {
        switch (alter_parts) {
        case 0:
            enter_parts[0].iov_len = 0;
            break;
        case 1:
            enter_parts[0].iov_len = 97;
            break;
        case 2:
            enter_parts[1].iov_len = SIZE_MAX;
            break;
        case 3:
            ++enter_parts[1].iov_len;
            break;
        case 4:
            enter_parts[1].iov_base = startup.context.workspace;
            break;
        case 5:
            enter_parts[1].iov_base = NULL;
            break;
        default:
            enter_parts[1].iov_base = (void *)(UINTPTR_MAX - 1);
            break;
        }
    }
    if (enter_change == 1)
        startup.context.map.slots[1] =
            (struct aefd_binding){AEFD_BIND_FILE, 4, 0, 0};
    if (enter_change == 2)
        startup.context.map.slots[1] =
            (struct aefd_binding){AEFD_BIND_PIPE, 3, 0, 0};
    if (reenter) {
        const struct iovec part = {(void *)"x", 1};
        int saved = errno;
        assert(aether_zsh_vector_write(1, &part, 1) == -1 && errno == EBUSY);
        errno = saved;
    }
    return 0;
}
void aefd_native_leave(struct aefd_native *native)
{
    assert(native == &startup.context.native && native->active);
    native->active = 0;
    ++leaves;
    if (leave_change)
        startup.context.map.slots[1] =
            (struct aefd_binding){AEFD_BIND_PIPE, 3, 0, 0};
}
static void setup(unsigned kind)
{
    memset(&startup, 0, sizeof startup);
    sent = received = used = calls = file_calls = stream_calls = enters =
        leaves = closes = 0;
    unknown = enter_change = leave_change = reenter = fail_enter = 0;
    outcome = INT64_MAX;
    enter_parts = NULL;
    alter_parts = 0;
    fault_at = 0;
    fault = -ENOSPC;
    struct aefd_context *c = &startup.context;
    c->state = 1;
    c->map.generation = 7;
    c->map.slots[1] = (struct aefd_binding){kind,
                                            kind == AEFD_BIND_FILE   ? 4
                                            : kind == AEFD_BIND_PIPE ? 3
                                                                     : 1,
                                            0, 0};
    assert(aefd_client_init(&c->client,
                            (struct aefd_io){NULL, receive_frame, send_frame,
                                             wait_frame, close_frame},
                            c->workspace, 7));
    c->session =
        (struct aefd_session){.map = &c->map,
                              .client = &c->client,
                              .initialized = 1,
                              .adapters = {.writer = {NULL, stream_write}}};
    assert(outside_context(descriptor, sizeof descriptor) &&
           outside_context(target, sizeof target));
    errno = ERANGE;
}
#ifdef AEFD_PACKAGE_QUERY
static void exact_record(const unsigned char *bytes, size_t length,
                         size_t boundary, int two)
{
    setup(AEFD_BIND_FILE);
    for (size_t at = 0; at < length;) {
        unsigned char buffer[512];
        size_t n = at ? length - at : boundary, staged = two ? n / 2 : 0;
        memcpy(buffer, bytes + at, staged);
        FILE file = {.fd = 1,
                     .buf = buffer,
                     .buf_size = sizeof buffer,
                     .wbase = buffer,
                     .wpos = buffer + staged};
        assert(aefd_test_stdio_write(&file, bytes + at + staged, n - staged) ==
               n - staged);
        assert(!file.flags && errno == ERANGE);
        at += n;
    }
    assert(used == length && !memcmp(captured, bytes, length));
#ifdef AEFD_PACKAGE_IMPORT
    assert(file_calls == (unsigned)(two ? 3 : 2));
#else
    assert(file_calls == (length == 409 ? 27U : 17U));
#endif
    printf("STDIO_RECORD bytes=%zu two=%d file_calls=%u exact=PASS\n", length,
           two, file_calls);
}
#endif
int main(void)
{
    assert(sizeof descriptor - 1 == 409 && sizeof target - 1 == 259);
#ifdef AEFD_PACKAGE_QUERY
    for (int two = 0; two <= 1; ++two) {
        exact_record(descriptor, sizeof descriptor - 1, 354, two);
        exact_record(target, sizeof target - 1, 77, two);
    }
#else
    setup(AEFD_BIND_FILE);
    const struct iovec denied = {(void *)descriptor, 409};
    assert(aether_zsh_vector_write(1, &denied, 1) == -1 && errno == EROFS &&
           !calls);
#endif
    unsigned char bytes[5000];
    for (size_t i = 0; i < sizeof bytes; ++i)
        bytes[i] = (unsigned char)i;
    for (unsigned kind = AEFD_BIND_PIPE; kind <= AEFD_BIND_TERMINAL;
         kind += 2) {
        setup(kind);
        const struct iovec parts[2] = {{bytes, 3}, {bytes + 3, 20}};
        assert(aether_zsh_vector_write(1, parts, 2) == 16 && used == 16 &&
               !memcmp(captured, bytes, 16));
        assert(stream_calls == 1 && !file_calls && enters == 1 && leaves == 1);
        setup(kind);
        outcome = 0;
        assert(aether_zsh_vector_write(1, parts, 2) == -1 && errno == EIO &&
               calls == 1);
        setup(kind);
        outcome = 5;
        assert(aether_zsh_vector_write(1, parts, 2) == 5 && used == 5 &&
               calls == 1);
        setup(kind);
        outcome = -EPIPE;
        assert(aether_zsh_vector_write(1, parts, 2) == -1 && errno == EPIPE &&
               calls == 1);
        setup(kind);
        unknown = 1;
        assert(aether_zsh_vector_write(1, parts, 2) == -1 && errno == EIO &&
               calls == 1 && closes == 1);
        setup(kind);
        assert(aether_zsh_vector_write(1, NULL, 0) == 0 && !used);
    }
#ifdef AEFD_PACKAGE_IMPORT
    for (size_t n = 4095; n <= 4097; ++n) {
        setup(AEFD_BIND_FILE);
        const struct iovec part = {bytes, n};
        assert(aether_zsh_vector_write(1, &part, 1) ==
               (long)(n > 4096 ? 4096 : n));
        assert(used == (n > 4096 ? 4096 : n) && !memcmp(captured, bytes, used));
    }
    for (unsigned change = 0; change <= 6; ++change) {
        setup(AEFD_BIND_FILE);
        struct iovec altered[2] = {{bytes, 3}, {bytes + 3, 20}};
        enter_parts = altered;
        alter_parts = change;
        assert(aether_zsh_vector_write(1, altered, 2) == -1 &&
               errno == (change <= 3 ? EINVAL : EFAULT) && enters == 1 &&
               leaves == 1 && !calls);
    }
    setup(AEFD_BIND_FILE);
    const struct iovec empty_first[2] = {{NULL, 0}, {bytes, 20}};
    assert(aether_zsh_vector_write(1, empty_first, 2) == 20 && file_calls == 1);
    setup(AEFD_BIND_FILE);
    const struct iovec parts[2] = {{bytes, 3}, {bytes + 3, 20}};
    assert(aether_zsh_vector_write(1, parts, 2) == 23 && used == 23 &&
           file_calls == 1 && !memcmp(captured, bytes, 23));
    for (size_t n = 95; n <= 97; ++n) {
        setup(AEFD_BIND_FILE);
        const struct iovec boundary[2] = {{bytes, 3}, {bytes + 3, n - 3}};
        size_t want = n <= 96 ? n : 3;
        assert(aether_zsh_vector_write(1, boundary, 2) == (long)want &&
               used == want && calls == 1 && !memcmp(captured, bytes, want));
    }
    for (int64_t answer = -1; answer <= 7; ++answer) {
        setup(AEFD_BIND_FILE);
        outcome = answer < 0 ? -ENOSPC : answer;
        long got = aether_zsh_vector_write(1, parts, 2);
        assert(got == (answer > 0 ? answer : -1) && calls == 1 &&
               used == (answer > 0 ? (size_t)answer : 0));
        assert(errno == (answer < 0 ? ENOSPC : answer == 0 ? EIO : ERANGE));
    }
    setup(AEFD_BIND_FILE);
    unknown = 1;
    assert(aether_zsh_vector_write(1, parts, 2) == -1 && errno == EIO &&
           calls == 1 && closes == 1);
    setup(AEFD_BIND_FILE);
    enter_change = 2;
    assert(aether_zsh_vector_write(1, parts, 2) == 16 && stream_calls == 1 &&
           !file_calls);
    setup(AEFD_BIND_FILE);
    assert(aether_zsh_vector_write(1, NULL, 0) == 0 && file_calls == 1);
    setup(AEFD_BIND_FILE);
    outcome = 7;
    const struct iovec large = {bytes, sizeof bytes};
    assert(aether_zsh_vector_write(1, &large, 1) == 7 && calls == 1 &&
           used == 7);
    setup(AEFD_BIND_FILE);
    outcome = 0;
    assert(aether_zsh_vector_write(1, &large, 1) == -1 && errno == EIO &&
           calls == 1);
    setup(AEFD_BIND_FILE);
    outcome = -ENOSPC;
    assert(aether_zsh_vector_write(1, &large, 1) == -1 && errno == ENOSPC &&
           calls == 1 && startup.context.client.live);
    setup(AEFD_BIND_FILE);
    unknown = 1;
    assert(aether_zsh_vector_write(1, &large, 1) == -1 && errno == EIO &&
           calls == 1 && closes == 1);
    for (size_t i = 0; i < sizeof startup.context.workspace; ++i)
        assert(!startup.context.workspace[i]);
    assert(aether_zsh_vector_write(1, &large, 1) == -1 && calls == 1);
    setup(AEFD_BIND_PIPE);
    enter_change = reenter = 1;
    assert(aether_zsh_vector_write(1, &large, 1) == 4096 && file_calls == 1 &&
           !stream_calls);
    setup(AEFD_BIND_FILE);
    enter_change = 2;
    assert(aether_zsh_vector_write(1, &large, 1) == 16 && stream_calls == 1 &&
           !file_calls);
    setup(AEFD_BIND_FILE);
    startup.context.map.generation = 8;
    assert(aether_zsh_vector_write(1, &large, 1) == -1 && errno == EIO &&
           !calls && closes == 1);
    setup(AEFD_BIND_FILE);
    fail_enter = 1;
    assert(aether_zsh_vector_write(1, &large, 1) == -1 && errno == EIO &&
           !calls && closes == 1 && !leaves);
    setup(AEFD_BIND_FILE);
    startup.context.map.slots[1].reserved = 1;
    assert(aether_zsh_vector_write(1, &large, 1) == -1 && errno == EIO &&
           !calls && closes == 1);
    setup(AEFD_BIND_FILE);
    struct iovec bad[2] = {{bytes, 20}, {startup.context.workspace, 1}};
    assert(aether_zsh_vector_write(1, bad, 2) == -1 && errno == EFAULT &&
           !enters && !calls);
    bad[1] = (struct iovec){(void *)(UINTPTR_MAX - 1), 8};
    assert(aether_zsh_vector_write(1, bad, 2) == -1 && errno == EFAULT &&
           !enters);
    assert(aether_zsh_vector_write(1, (void *)&startup.context, 1) == -1 &&
           errno == EFAULT && !enters);
    assert(aether_zsh_vector_write(1, NULL, 1) == -1 && errno == EFAULT &&
           !enters);
    assert(aether_zsh_vector_write(1, bad, -1) == -1 && errno == EINVAL &&
           !enters);
    assert(aether_zsh_vector_write(1, bad, 3) == -1 && errno == EINVAL &&
           !enters);
    bad[0] = (struct iovec){bytes, (size_t)SSIZE_MAX};
    bad[1] = (struct iovec){bytes, 1};
    assert(aether_zsh_vector_write(1, bad, 2) == -1 && errno == EINVAL &&
           !enters);
    setup(AEFD_BIND_FILE);
    unsigned char large_buffer[16];
    FILE all_file = {.fd = 1,
                     .buf = large_buffer,
                     .buf_size = 16,
                     .wbase = large_buffer,
                     .wpos = large_buffer};
    assert(aefd_test_stdio_write(&all_file, bytes, sizeof bytes) ==
               sizeof bytes &&
           !all_file.flags);
    assert(calls == 2 && requested[0] == 4096 && requested[1] == 904 &&
           enters == 2 && leaves == 2);
    assert(used == sizeof bytes && !memcmp(captured, bytes, sizeof bytes));
    for (int uncertain = 0; uncertain <= 1; ++uncertain) {
        setup(AEFD_BIND_FILE);
        unknown = uncertain;
        outcome = uncertain ? INT64_MAX : 7;
        unsigned char buffer[16];
        FILE file = {.fd = 1,
                     .buf = buffer,
                     .buf_size = 16,
                     .wbase = buffer,
                     .wpos = buffer};
        size_t wrote = aefd_test_stdio_write(&file, bytes, 100);
        assert(uncertain ? wrote == 0 && file.flags == F_ERR && calls == 1
                         : wrote == 100 && !file.flags && used == 100);
        if (!uncertain)
            assert(!memcmp(captured, bytes, 100));
    }
    setup(AEFD_BIND_FILE);
    leave_change = 1;
    unsigned char buffer[16];
    FILE file = {.fd = 1,
                 .buf = buffer,
                 .buf_size = 16,
                 .wbase = buffer,
                 .wpos = buffer};
    assert(aefd_test_stdio_write(&file, bytes, 4100) == 4100 &&
           file_calls == 1 && stream_calls == 1 && used == 4100);
    assert(!memcmp(captured, bytes, 4100));
    setup(AEFD_BIND_FILE);
    outcome = 7;
    fault_at = 2;
    file = (FILE){.fd = 1,
                  .buf = buffer,
                  .buf_size = 16,
                  .wbase = buffer,
                  .wpos = buffer};
    assert(aefd_test_stdio_write(&file, bytes, 20) == 7 &&
           file.flags == F_ERR && calls == 2 && used == 7 && errno == ENOSPC);
    setup(AEFD_BIND_FILE);
    outcome = 3;
    fault_at = 2;
    memcpy(buffer, bytes, 3);
    file = (FILE){.fd = 1,
                  .buf = buffer,
                  .buf_size = 16,
                  .wbase = buffer,
                  .wpos = buffer + 3};
    assert(aefd_test_stdio_write(&file, bytes + 3, 20) == 0 &&
           file.flags == F_ERR && calls == 2 && used == 3 && errno == ENOSPC);
#endif
    printf("STDIO_VECTOR profile=%s PASS\n",
#ifdef AEFD_PACKAGE_IMPORT
           "import"
#elif defined(AEFD_PACKAGE_QUERY)
           "query"
#else
           "hash"
#endif
    );
    return 0;
}
