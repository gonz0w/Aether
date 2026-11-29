/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual C context/table/fork/wait bodies and Rust pipe owner, recorded
 * transport. */
#include "fd-fork-stage.h"
#include "fd-pipe.h"
#include "fd-zsh-process.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
extern int64_t aefd_query_owner_pipe(unsigned, unsigned char *);
long __aether_waitpid(int, int *, int);
struct fixture {
    struct aefd_fork process;
    unsigned char request[32], reply[32];
    size_t sent, received;
    unsigned object, closes, mode;
};
static struct fixture f;
struct aefd_startup *aefd_shell_external_startup(void)
{
    return &f.process.boot;
}
_Noreturn void __real__exit(int status)
{
    fprintf(stderr, "unexpected exit %d\n", status);
    abort();
}
static uint32_t word32(const unsigned char *raw, unsigned at)
{
    return (uint32_t)raw[at] | (uint32_t)raw[at + 1] << 8 |
           (uint32_t)raw[at + 2] << 16 | (uint32_t)raw[at + 3] << 24;
}
static int64_t call(void *owner, uint64_t op, uint64_t cap, uint64_t address,
                    uint64_t length, uint64_t tail)
{
    struct fixture *x = owner;
    if (op == 0x1000e) {
        assert(tail == 8 && address);
        if (cap == 0) {
            assert(length);
            *(uint64_t *)(uintptr_t)length = 0;
        } else
            assert(cap == 2 && !length);
        return 0;
    }
    if (op == 0x24003) {
        assert(cap == 71 || cap == 72);
        ++x->closes;
        return 0;
    }
    assert(!tail && address && length && length <= 16);
    if (op == 0x24002) {
        assert(cap == 72 && x->sent + length <= 32);
        memcpy(x->request + x->sent, (void *)(uintptr_t)address,
               (size_t)length);
        x->sent += (size_t)length;
        if (x->sent == 32) {
            memset(x->reply, 0, 32);
            unsigned request = word32(x->request, 0);
            if (request == 82) {
                assert(aefd_query_owner_pipe(x->object++, x->reply) == 0);
            } else if (request == 68) {
                assert(x->mode == 1);
                x->reply[0] = 10;
            } else
                assert(request == 3);
        }
    } else {
        assert(op == 0x24001 && cap == 71 && x->received + length <= 32);
        memcpy((void *)(uintptr_t)address, x->reply + x->received,
               (size_t)length);
        x->received += (size_t)length;
        if (x->received == 32) {
            x->received = 0;
            x->sent = 0;
            memset(x->request, 0, 32);
        }
    }
    return (int64_t)length;
}
static void initialize(unsigned slot)
{
    memset(&f, 0, sizeof f);
    unsigned char map[128] = {0};
    memcpy(map, AEFD_MAP_MAGIC, 8);
    aefd_put(map, 1, 1);
    aefd_put(map, 2, 16);
    map[64] = AEFD_BIND_NULL;
    map[65] = 1;
    struct aefd_native_source sources[AEFD_SOURCE_COUNT] = {{0}};
    unsigned generations[AEFD_PIPE_COUNT] = {0};
    for (unsigned i = 1; i < 3; ++i) {
        map[64 + i * 4] = AEFD_BIND_TERMINAL;
        map[65 + i * 4] = (unsigned char)i;
        sources[i] = (struct aefd_native_source){UINT32_C(0x7a000001) | i << 16,
                                                 i, 2, 16};
    }
    assert(aefd_context_init(&f.process.boot.context, call, &f, 71, 72, map,
                             sizeof map, 1, sources, generations,
                             UINT32_C(0x76050001)) == 0);
    f.process.boot.phase = 2;
    f.process.boot.hash_role = 1;
    f.process.boot.identity = (struct aether_fs_session_identity){slot, 1, 1};
}
static struct aefd_pipe_result receipt(void *context)
{
    return *(const struct aefd_pipe_result *)context;
}
static void table_receipt_controls(void)
{
    unsigned objects =
#ifdef AEFD_ZSH_HELPER_ENTRY
        2;
#else
        4;
#endif
    for (unsigned object = 0; object < objects; ++object) {
        initialize(2);
        struct aefd_pipe_result reply = {1, 0, 3 + object * 2, 4 + object * 2};
        struct aefd_pipe_creator source = {&reply, receipt};
        int pair[2] = {-1, -1};
        struct aefd_context *context = &f.process.boot.context;
        assert(aefd_table_pipe(&context->map, &context->client, &source, pair,
                               0) == 0);
        assert(context->client.live &&
               context->map.slots[pair[0]].selector == reply.read_selector);
        struct aefd_bindings before = context->map;
        pair[0] = pair[1] = -1;
        assert(aefd_table_pipe(&context->map, &context->client, &source, pair,
                               0) == -5);
        assert(!context->client.live && pair[0] == -1 && pair[1] == -1);
        assert(!memcmp(&before, &context->map, sizeof before));
    }
    static const unsigned invalid[][2] = {
        {2, 3}, {4, 5},  {9, 9}, {9, 11}, {11, 12},
#ifdef AEFD_ZSH_HELPER_ENTRY
        {7, 8}, {9, 10},
#endif
    };
    for (unsigned index = 0; index < sizeof invalid / sizeof *invalid;
         ++index) {
        initialize(2);
        struct aefd_pipe_result reply = {1, 0, invalid[index][0],
                                         invalid[index][1]};
        struct aefd_pipe_creator source = {&reply, receipt};
        struct aefd_context *context = &f.process.boot.context;
        struct aefd_bindings before = context->map;
        int pair[2] = {-1, -1};
        assert(aefd_table_pipe(&context->map, &context->client, &source, pair,
                               0) == -5);
        assert(!context->client.live && pair[0] == -1 && pair[1] == -1);
        assert(!memcmp(&before, &context->map, sizeof before));
    }
}
#ifndef AEFD_ZSH_HELPER_ENTRY
static int all_pipe_receipts(void)
{
    initialize(2);
    for (unsigned object = 0; object < 4; ++object) {
        int pair[2] = {-1, -1};
        int64_t status = aefd_context_pipe(&f.process.boot.context, pair, 0);
        if (status) {
            struct aefd_finish finish = {0};
            assert(aefd_context_finish(&f.process.boot.context, &finish) == 0);
            fprintf(
                stderr,
                "pipe object=%u rsel=%u status=%lld live=%d finish_unknown=%u "
                "remaining=%u first_error=%lld exit141=%d\n",
                object, 3 + 2 * object, (long long)status,
                f.process.boot.context.client.live, finish.unknown,
                finish.remaining, (long long)finish.first_error,
                !!(finish.unknown || finish.remaining || finish.first_error));
            return 1;
        }
        assert(f.process.boot.context.map.slots[pair[0]].selector ==
               3 + object * 2);
        assert(f.process.boot.context.map.slots[pair[1]].selector ==
               4 + object * 2);
    }
    struct aefd_finish finish = {0};
    assert(aefd_context_finish(&f.process.boot.context, &finish) == 0);
    assert(!finish.unknown && !finish.remaining && !finish.first_error &&
           f.closes == 2);
    return 0;
}
static void fifth_shell_waits(void)
{
    initialize(5);
    f.mode = 1;
    int status = 99;
    assert(__aether_waitpid(10, &status, 0) == 10);
    assert(status == 0 && f.process.boot.context.client.live);
}
static void parent_collects_last_child_pid(void)
{
    initialize(1);
    f.process.phase = AEFD_FORK_ARMED;
    f.process.sequence = 7;
    f.process.counter = 7;
    f.process.budget = AEFD_IO_BUDGET;
    f.process.boot.context.native.active = 1;
    assert(aefd_zsh_receipt_encode(f.reply, "AEZFR001", 7, 111));
    assert(aefd_fork_parent(&f.process, 111) == 111);
    assert(f.process.phase == AEFD_FORK_IDLE &&
           f.process.boot.context.client.live);
}
#endif
int main(void)
{
    table_receipt_controls();
#ifdef AEFD_ZSH_HELPER_ENTRY
    initialize(2);
    f.process.boot.context.native.factory = 0;
    int pair[2] = {-1, -1};
    assert(aefd_context_pipe(&f.process.boot.context, pair, 0) == -38);
    assert(f.process.boot.context.client.live && !f.object && !f.closes);
    puts("QUERY_HELPER_PIPE_AUTHORITY_UNCHANGED_PASS");
    return 0;
#else
    if (all_pipe_receipts())
        return 1;
    fifth_shell_waits();
    parent_collects_last_child_pid();
    puts("QUERY_FOUR_PIPE_AND_FIFTH_PROCESS_LIFETIME_PASS");
#endif
}
