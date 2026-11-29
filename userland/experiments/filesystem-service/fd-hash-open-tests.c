/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual bound open/open64 and dup2 -> Zsh/hash/session/client routes. Startup/native
 * mask calls and FILE replies are fixtures; production Rust resolves paths.
 * This does not exercise Files authentication, ZFS or native startup/authority.
 */
#include "fd-libc.h"
#include "fd-zsh-external.h"
#ifdef AEFD_PACKAGE_HASH
#include "fd-hash-native.h"
#endif
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int aefd_test_open(const char *, int, ...);
int aefd_test_open64(const char *, int, ...);
int aefd_test_fcntl(int, int, ...);
int aefd_test_dup2(int, int);
int aefd_test_pipe(int[2]);
extern int64_t hash_open_test_path(const unsigned char *, size_t);
static unsigned char request[320], reply[128];
static size_t sent, received, reply_bytes, position;
static unsigned exchanges, file_closes, transport_closes, read_error;
static unsigned pipe_creations, console_closes, pipe_closes[2];
static unsigned char pipe_output[16];
static size_t pipe_output_bytes;
static const unsigned char script[] = "#!/bin/sh\n";
static void respond(void)
{
    memset(reply, 0, sizeof reply);
    memcpy(reply, AEFD_MAGIC, 8);
    aefd_put(reply, 2, 1);
    aefd_put(reply, 3, aefd_word(request, 3));
    unsigned op = (unsigned)aefd_word(request, 1);
    if (op == 1) {
        int64_t node =
            hash_open_test_path(request + 64, (size_t)aefd_word(request, 5));
        if (node < 0)
            aefd_put(reply, 1, (uint64_t)node);
        else {
            aefd_put(reply, 4, 3);
            position = 0;
        }
    } else if (op == 2) {
        if (read_error)
            aefd_put(reply, 1, (uint64_t)-5);
        else {
            size_t n = sizeof script - 1 - position;
            if (n > aefd_word(request, 5))
                n = (size_t)aefd_word(request, 5);
            aefd_put(reply, 4, n);
            aefd_put(reply, 5, n);
            memcpy(reply + 64, script + position, n);
            position += n;
        }
    } else if (op == 4)
        aefd_put(reply, 4, 4);
    else if (op != 6) {
        assert(op == 5);
        ++file_closes;
    }
    reply_bytes = 64 + (aefd_word(reply, 5) ? 64 : 0);
    received = 0;
    ++exchanges;
}
static int64_t send_frame(void *unused, const unsigned char *p, size_t n)
{
    (void)unused;
    assert(sent + n <= sizeof request);
    memcpy(request + sent, p, n);
    sent += n;
    size_t expected = 64;
    if (sent >= 64 && aefd_word(request, 1) == 1)
        expected += ((size_t)aefd_word(request, 5) + 63) / 64 * 64;
    if (sent == expected) {
        respond();
        sent = 0;
    }
    return (int64_t)n;
}
static int64_t receive_frame(void *unused, unsigned char *p, size_t n)
{
    (void)unused;
    assert(received + n <= reply_bytes);
    memcpy(p, reply + received, n);
    received += n;
    return (int64_t)n;
}
static int wait_frame(void *unused, int writing)
{
    (void)unused;
    (void)writing;
    assert(!"unexpected retry");
    return -5;
}
static struct aefd_close_result close_frames(void *unused)
{
    (void)unused;
    ++transport_closes;
    return (struct aefd_close_result){0, 0};
}
static int64_t native(void *unused, uint64_t op, uint64_t a, uint64_t b,
                      uint64_t c, uint64_t d)
{
    (void)unused;
    (void)a;
    (void)b;
    (void)c;
    assert(op == 0x1000e && d == 8);
    return 0;
}
static struct aefd_startup *setup(void)
{
    struct aefd_startup *b = aefd_shell_external_startup();
    memset(b, 0, sizeof *b);
    unsigned char map[128] = {0};
    memcpy(map, AEFD_MAP_MAGIC, 8);
    aefd_put(map, 1, 1);
    aefd_put(map, 2, 16);
    struct aefd_native_source sources[7] = {{0}};
    unsigned history[2] = {0};
    assert(aefd_native_init(&b->context.native, native, NULL, 1, 2, sources,
                            history, 0));
    struct aefd_io io = {NULL, receive_frame, send_frame, wait_frame,
                         close_frames};
    assert(aefd_session_init(&b->context.session, &b->context.map,
                             &b->context.client, map, sizeof map, 1, io,
                             b->context.workspace,
                             (struct aefd_adapters){0}) == 0);
    b->context.state = 1;
    b->phase = 2;
    return b;
}
_Noreturn void __real__exit(int status)
{
    (void)status;
    assert(!"unexpected binding termination");
    abort();
}
static struct aefd_pipe_result create_pipe(void *context)
{
    struct aefd_native *native = context;
    native->sources[3] = (struct aefd_native_source){0x79000101, 3, 1, 16};
    native->sources[4] = (struct aefd_native_source){0x79000102, 4, 2, 16};
    native->generations[0] = 1;
    ++pipe_creations;
    return (struct aefd_pipe_result){1, 0, 3, 4};
}
static struct aefd_stream_result write_pipe(void *unused, unsigned kind,
                                             unsigned selector,
                                             const unsigned char *bytes,
                                             size_t count)
{
    (void)unused;
    assert(kind == AEFD_BIND_PIPE && selector == 4);
    assert(!pipe_closes[1] && pipe_output_bytes + count <= sizeof pipe_output);
    memcpy(pipe_output + pipe_output_bytes, bytes, count);
    pipe_output_bytes += count;
    return (struct aefd_stream_result){1, (int64_t)count};
}
static struct aefd_stream_close_result close_stream(void *context, unsigned kind,
                                                      unsigned selector)
{
    struct aefd_native *native = context;
    if (kind == AEFD_BIND_CONSOLE) {
        assert(selector == 1);
        ++console_closes;
    } else {
        assert(kind == AEFD_BIND_PIPE && (selector == 3 || selector == 4));
        ++pipe_closes[selector - 3];
    }
    native->sources[selector] = (struct aefd_native_source){0};
    return (struct aefd_stream_close_result){1, 1, 0};
}
static void pipe_to_stdout(struct aefd_startup *b)
{
    b->context.map.slots[1] = (struct aefd_binding){AEFD_BIND_CONSOLE, 1, 1, 0};
    b->context.native.sources[1] = (struct aefd_native_source){102, 1, 2, 16};
    b->context.session.adapters.creator =
        (struct aefd_pipe_creator){&b->context.native, create_pipe};
    b->context.session.adapters.writer =
        (struct aefd_stream_writer){NULL, write_pipe};
    b->context.session.adapters.closer =
        (struct aefd_stream_closer){&b->context.native, close_stream};
    int pair[2] = {-1, -1};
    errno = EDOM;
    assert(aefd_test_pipe(pair) == 0 && errno == EDOM);
    assert(pair[0] == 0 && pair[1] == 2 && pipe_creations == 1);
    assert(aefd_test_fcntl(pair[1], F_SETFD, FD_CLOEXEC) == 0);
    struct aefd_bindings before = b->context.map;
#if defined(AEFD_PACKAGE_HASH) && !defined(AEFD_ZSH_HELPER_ENTRY)
    assert(aefd_test_dup2(pair[1], 1) == 1 && errno == EDOM);
    assert(console_closes == 1 && !pipe_closes[1]);
    assert(aefd_test_fcntl(1, F_GETFD) == 0);
    assert(aefd_test_fcntl(pair[1], F_GETFD) == FD_CLOEXEC);
    assert(aefd_context_close(&b->context, pair[1]) == 0);
    assert(!pipe_closes[1]);
    assert(aefd_context_write(&b->context, 1, (const unsigned char *)"mk\n", 3) == 3);
    assert(pipe_output_bytes == 3 && !memcmp(pipe_output, "mk\n", 3));
    assert(aefd_context_close(&b->context, 1) == 0 && pipe_closes[1] == 1);
#else
    assert(aefd_test_dup2(pair[1], 1) == -1 && errno == EOPNOTSUPP);
    assert(!memcmp(&before, &b->context.map, sizeof before));
    assert(!console_closes && !pipe_closes[1] && !pipe_output_bytes);
    assert(aefd_context_close(&b->context, pair[1]) == 0 && pipe_closes[1] == 1);
    assert(aefd_context_close(&b->context, 1) == 0 && console_closes == 1);
#endif
    (void)before;
    assert(aefd_context_close(&b->context, pair[0]) == 0 && pipe_closes[0] == 1);
    assert(b->context.client.live && !transport_closes);
}
int main(void)
{
    struct aefd_startup *b = setup();
    int (*bound[2])(const char *, int, ...) = {aefd_test_open,
                                               aefd_test_open64};
    for (unsigned which = 0; which < 2; ++which) {
        unsigned before = exchanges;
        errno = EDOM;
        int fd = bound[which]("mk/verify-metadata.sh", O_RDONLY | O_NOCTTY);
#ifdef AEFD_PACKAGE_HASH
        assert(fd == 0 && errno == EDOM);
        int moved = aefd_test_fcntl(fd, F_DUPFD, 10);
        assert(moved == 10 && errno == EDOM);
        assert(aefd_test_fcntl(moved, F_SETFD, FD_CLOEXEC) == 0 &&
               errno == EDOM);
        assert(aefd_test_fcntl(moved, F_GETFD) == FD_CLOEXEC && errno == EDOM);
        assert(aefd_context_close(&b->context, fd) == 0);
        unsigned char bytes[32] = {0};
        assert(aefd_context_read(&b->context, moved, bytes, sizeof bytes) ==
               sizeof script - 1);
        assert(!memcmp(bytes, script, sizeof script - 1));
        assert(aefd_context_read(&b->context, moved, bytes, sizeof bytes) == 0);
        assert(aefd_context_close(&b->context, moved) == 0);
        assert(aefd_context_read(&b->context, fd, bytes, sizeof bytes) == -9);
        errno = EDOM;
        fd = bound[which]("/pkg/mk/verify-metadata.sh",
                          O_RDONLY | O_NOCTTY | O_CLOEXEC);
        assert(fd == 0 && errno == EDOM &&
               b->context.map.slots[fd].cloexec == 1);
        assert(aefd_context_close(&b->context, fd) == 0);
        const char *forbidden[] = {"/etc/zshenv", "/pkg/bin/other",
                                   "mk/missing"};
        for (unsigned i = 0; i < 3; ++i) {
            errno = 0;
            assert(bound[which](forbidden[i], O_RDONLY | O_NOCTTY) == -1 &&
                   errno == ENOENT);
        }
        before = exchanges;
        const int writes[] = {O_WRONLY, O_RDWR, O_TRUNC, O_APPEND};
        for (unsigned i = 0; i < 4; ++i) {
            errno = 0;
            assert(bound[which]("mk/verify-metadata.sh", writes[i],
                                (mode_t)0600) == -1 &&
                   errno == EROFS);
        }
        /* Host mode_t is narrower than musl's. Avoid undefined host variadic
         * promotion; exercise the unchanged create denial in its actual body.
         */
        errno = 0;
        assert(aefd_hash_open("mk/verify-metadata.sh", O_CREAT, 0600) == -1 &&
               errno == EROFS);
        assert(exchanges == before);
#else
        assert(fd == -1 && errno == EOPNOTSUPP && exchanges == before);
#endif
    }
#ifdef AEFD_PACKAGE_HASH
    int fd = aefd_test_open("mk/verify-metadata.sh", O_RDONLY | O_NOCTTY);
    assert(fd == 0);
    read_error = 1;
    unsigned char bytes[1] = {0xa5};
    assert(aefd_context_read(&b->context, fd, bytes, sizeof bytes) == -5 &&
           bytes[0] == 0xa5);
    assert(aefd_context_close(&b->context, fd) == 0);
    assert(file_closes == 7 && !transport_closes);
    pipe_to_stdout(b);
#ifdef AEFD_ZSH_HELPER_ENTRY
    puts("HASH_TOOL_BOUND_OPEN_DUP2_UNSUPPORTED_PASS");
#else
    puts("HASH_BOUND_OPEN_PASS");
    puts("HASH_SHELL_BOUND_PIPE_DUP2_PASS");
#endif
#else
    pipe_to_stdout(b);
    assert(!transport_closes);
    puts("GENERIC_BOUND_OPEN_UNCHANGED_PASS");
    puts("GENERIC_BOUND_DUP2_UNSUPPORTED_PASS");
#endif
}
