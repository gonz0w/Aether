/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual C encoder and Rust stream core, with recorded native transport only. */
#include "fd-native.h"
#include <assert.h>
#include <stdio.h>
extern int64_t hash_pipe_read_test(const unsigned char *, unsigned char *, unsigned);
struct fixture {
    struct aefd_native native;
    unsigned char request[32], reply[32];
    size_t sent, received, step;
    uint64_t mask;
    unsigned available;
};
static int64_t call(void *context, uint64_t op, uint64_t cap, uint64_t a,
                    uint64_t count, uint64_t tail)
{
    struct fixture *f = context;
    if (op == 0x1000e) {
        assert(cap == 0 && tail == 8 && a && count);
        *(uint64_t *)(uintptr_t)count = f->mask;
        return 0;
    }
    assert(!tail && a && count && count <= 16);
    size_t n = count < f->step ? (size_t)count : f->step;
    if (op == 0x24002) {
        assert(cap == 72 && f->sent + n <= sizeof f->request);
        memcpy(f->request + f->sent, (void *)(uintptr_t)a, n);
        f->sent += n;
        if (f->sent == sizeof f->request) {
            if (f->request[8] >= 3)
                assert(hash_pipe_read_test(f->request, f->reply, f->available) == 0);
            else {
                f->reply[0] = 3;
                memcpy(f->reply + 16, "mk\n", 3);
            }
        }
    } else {
        assert(op == 0x24001 && cap == 71 && f->sent == 32);
        assert(f->received + n <= sizeof f->reply);
        memcpy((void *)(uintptr_t)a, f->reply + f->received, n);
        f->received += n;
    }
    return (int64_t)n;
}
static void reading(unsigned selector, uint64_t mask, unsigned available, size_t step)
{
    struct fixture f = {.step = step, .mask = mask, .available = available};
    struct aefd_native_source sources[7] = {{0}};
    unsigned history[2] = {0};
    unsigned object = selector >= 3 ? (selector - 3) / 2 : 0;
    uint32_t reference = selector >= 3 ? 0x79000101U | object << 16 : 0x7a000001U;
    sources[selector] = (struct aefd_native_source){reference, selector, 1, 16};
    if (selector >= 3)
        history[object] = 1;
    assert(aefd_native_init(&f.native, call, &f, 71, 72, sources, history, 0));
    assert(aefd_native_enter(&f.native) == 0);
    struct aefd_adapters adapters = aefd_native_adapters(&f.native);
    unsigned char output[16];
    memset(output, 0xa5, sizeof output);
    unsigned kind = selector >= 3 ? AEFD_BIND_PIPE : AEFD_BIND_TERMINAL;
    struct aefd_stream_result result =
        adapters.reader.read(adapters.reader.context, kind, selector, output, sizeof output);
    int signal_flag = !(mask & 2);
#ifdef AEFD_PACKAGE_HASH
    if (selector >= 3)
        signal_flag = 0;
#endif
    int64_t expected = available;
#ifndef AEFD_PACKAGE_HASH
    if (selector >= 3 && signal_flag)
        expected = -22;
#endif
    if (result.result != expected)
        fprintf(stderr, "pipe selector=%u mask=%llu byte16=%u receiver=%lld expected=%lld\n",
                selector, (unsigned long long)mask, f.request[16],
                (long long)result.result, (long long)expected);
    assert(result.complete == 1 && result.result == expected && !f.native.retired);
    assert(f.request[16] == signal_flag);
    for (unsigned i = 17; i < 32; ++i)
        assert(f.request[i] == 0);
    if (expected == 3)
        assert(!memcmp(output, "mk\n", 3));
    for (unsigned i = expected == 3 ? 3 : 0; i < sizeof output; ++i)
        assert(output[i] == 0xa5);
    if (selector >= 3) {
        unsigned char malformed[32], reply[32];
        memcpy(malformed, f.request, sizeof malformed);
        malformed[31] = 1;
        assert(hash_pipe_read_test(malformed, reply, available) == 0);
        assert((int32_t)aefd_word(reply, 0) == -22);
    }
}
int main(void)
{
    for (unsigned selector = 3; selector <= 5; selector += 2)
        for (unsigned mask = 0; mask <= 2; mask += 2)
            for (unsigned available = 0; available <= 3; available += 3)
                for (size_t step = 1; step <= 16; step *= 4)
                    reading(selector, mask, available, step);
    for (unsigned mask = 0; mask <= 2; mask += 2)
        reading(0, mask, 3, 16);
    puts("ACTUAL_C_RUST_PIPE_READ_AND_TERMINAL_FLAG_PASS");
}
