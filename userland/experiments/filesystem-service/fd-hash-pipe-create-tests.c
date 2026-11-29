/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual native adapter with complete Owner-receipt transport observations. */
#include "fd-native.h"
#include <assert.h>
#include <stdio.h>

struct fixture {
    struct aefd_native native;
    unsigned char request[32], reply[32];
    size_t sent, received, limit;
};
static unsigned cases;
static uint32_t get(const unsigned char *bytes, unsigned at)
{
    return (uint32_t)bytes[at] | (uint32_t)bytes[at + 1] << 8 |
           (uint32_t)bytes[at + 2] << 16 | (uint32_t)bytes[at + 3] << 24;
}
static void put(unsigned char *bytes, unsigned at, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i)
        bytes[at + i] = (unsigned char)(value >> (8 * i));
}
static int64_t call(void *context, uint64_t op, uint64_t cap, uint64_t address,
                    uint64_t count, uint64_t tail)
{
    struct fixture *f = context;
    assert(!tail && address && count && count <= 16);
    if (op == 0x24002) {
        assert(cap == 72 && f->sent + count <= 32);
        memcpy(f->request + f->sent, (void *)(uintptr_t)address, (size_t)count);
        f->sent += (size_t)count;
    } else {
        assert(op == 0x24001 && cap == 71 && f->sent == 32);
        if (count > f->limit - f->received)
            count = f->limit - f->received;
        memcpy((void *)(uintptr_t)address, f->reply + f->received,
               (size_t)count);
        f->received += (size_t)count;
    }
    return (int64_t)count;
}
static void init(struct fixture *f, unsigned object, unsigned history,
                 unsigned next)
{
    memset(f, 0, sizeof(*f));
    f->limit = 32;
    struct aefd_native_source sources[7] = {{0}};
    unsigned generations[2] = {0};
    generations[object] = history;
    assert(aefd_native_init(&f->native, call, f, 71, 72, sources, generations,
                            UINT32_C(0x76050001)));
    /* Entered transaction: native signal operations are outside this receipt
     * control. */
    f->native.active = 1;
    put(f->reply, 4, next);
    put(f->reply, 8, UINT32_C(0x79000001) | object << 16 | next << 8);
    put(f->reply, 12, UINT32_C(0x79000002) | object << 16 | next << 8);
    put(f->reply, 16, 3 + object * 2);
    put(f->reply, 20, 4 + object * 2);
    put(f->reply, 24, 256);
    put(f->reply, 28, 16);
}
static struct aefd_pipe_result create(struct fixture *f)
{
    struct aefd_adapters a = aefd_native_adapters(&f->native);
    struct aefd_pipe_result result = a.creator.create(a.creator.context);
    if (f->sent) {
        assert(f->sent == 32);
        assert(get(f->request, 0) == 82);
        assert(get(f->request, 4) == UINT32_C(0x76050001));
        assert(get(f->request, 8) == 1);
        for (unsigned i = 12; i < 32; ++i)
            assert(!f->request[i]);
    }
    return result;
}
static void reject(struct fixture *f)
{
    struct aefd_native_source before[7];
    unsigned history[2];
    memcpy(before, f->native.sources, sizeof before);
    memcpy(history, f->native.generations, sizeof history);
    struct aefd_pipe_result result = create(f);
    assert(!result.complete && result.status == -5 && f->native.retired);
    assert(!memcmp(before, f->native.sources, sizeof before));
    assert(!memcmp(history, f->native.generations, sizeof history));
    size_t sent = f->sent, received = f->received;
    assert(!create(f).complete && sent == f->sent && received == f->received);
    ++cases;
}
int main(void)
{
    /* First case reproduces the real root's zero-to-two complete receipt. */
    for (unsigned object = 0; object < 2; ++object)
        for (unsigned history = 0; history <= 9; ++history)
            for (unsigned next = 2; next <= 12; ++next) {
                unsigned generation = next % 11;
                struct fixture f;
                init(&f, object, history, generation);
#ifdef AEFD_PACKAGE_HASH
                int valid =
                    generation >= 1 && generation <= 9 && generation > history;
#else
                int valid = generation >= 1 && generation <= 9 &&
                            generation == history + 1;
#endif
                if (!valid) {
                    reject(&f);
                    continue;
                }
                struct aefd_pipe_result result = create(&f);
                if (!result.complete)
                    fprintf(stderr,
                            "object=%u history=%u received=%u rejected\n",
                            object, history, generation);
                unsigned selector = 3 + object * 2;
                assert(result.complete && !result.status && !f.native.retired);
                assert(result.read_selector == selector &&
                       result.write_selector == selector + 1);
                assert(f.native.generations[object] == generation);
                for (unsigned end = 0; end < 2; ++end) {
                    struct aefd_native_source s =
                        f.native.sources[selector + end];
                    assert(s.reference == get(f.reply, 8 + 4 * end));
                    assert(s.selector == selector + end &&
                           s.rights == end + 1 && s.bound == 16);
                }
                /* A replay stays invalid after both endpoints close locally. */
                memset(f.native.sources + selector, 0,
                       2 * sizeof f.native.sources[0]);
                f.sent = f.received = 0;
                reject(&f);
                ++cases;
            }
    for (unsigned object = 0; object < 2; ++object) {
        for (unsigned end = 0; end < 2; ++end) {
            struct fixture f;
            init(&f, object, 2, 5);
            unsigned selector = 3 + 2 * object + end;
            f.native.sources[selector] = (struct aefd_native_source){
                UINT32_C(0x79000200) | object << 16 | (end + 1), selector,
                end + 1, 16};
            reject(&f);
        }
        for (unsigned field = 0; field < 32; ++field) {
            struct fixture f;
            init(&f, object, 2, 3);
            f.reply[field] ^= 0x40;
            reject(&f);
        }
    }
    struct fixture f;
    init(&f, 0, 0, 1);
    f.limit = 31;
    reject(&f);
    init(&f, 0, 0, UINT32_MAX);
    reject(&f);
    init(&f, 0, 0, 1);
    memset(f.reply, 0, sizeof f.reply);
    put(f.reply, 0, (uint32_t)-5);
    reject(&f);
    init(&f, 0, 0, 1);
    f.native.factory = 0;
    struct aefd_pipe_result result = create(&f);
    assert(result.complete && result.status == -38 && !f.native.retired &&
           !f.sent);
    ++cases;
    init(&f, 0, 0, 1);
    memset(f.reply, 0, sizeof f.reply);
    put(f.reply, 0, (uint32_t)-23);
    result = create(&f);
    assert(result.complete && result.status == -23 && !f.native.retired);
    ++cases;
    printf("ACTUAL_C_PIPE_CREATE_RECEIPTS_PASS %u cases\n", cases);
}
