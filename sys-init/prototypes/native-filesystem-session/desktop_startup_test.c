/* SPDX-License-Identifier: BSD-2-Clause */
/* Host-only consumer of the real Rust export; no native trap or IPC. */
#include "fd-startup.h"
#include <assert.h>
#include <stdio.h>

_Static_assert(AEFD_STARTUP_BYTES == 304, "default desktop startup profile");

struct fixture {
    struct aefd_startup boot;
    unsigned char raw[AEFD_STARTUP_BYTES];
    struct aefd_startup_auxv observed;
    size_t offset, chunk;
    int64_t pid, parent;
    unsigned blocks, restores, closes;
    int again;
};
static int64_t call(void *owner, uint64_t op, uint64_t cap, uint64_t a,
                    uint64_t b, uint64_t c)
{
    struct fixture *f = owner;
    if (op == 0x1000e) {
        assert(a && c == 8);
        if (cap == 0) {
            assert(b && *(uint64_t *)(uintptr_t)a == UINT64_MAX);
            *(uint64_t *)(uintptr_t)b = 0x1234;
            ++f->blocks;
        } else {
            assert(cap == 2 && !b);
            assert(*(uint64_t *)(uintptr_t)a == 0x1234);
            ++f->restores;
        }
        return 0;
    }
    if (op == 0x10027 || op == 0x1006e) {
        assert(!cap && !a && !b && !c);
        return op == 0x10027 ? f->pid : f->parent;
    }
    if (op == 0x24003) {
        assert(!a && !b && !c);
        assert(cap == (f->closes ? f->observed.output : f->observed.input));
        assert(++f->closes <= 2);
        return 0;
    }
    if (op == 0x24004) {
        assert(cap == f->observed.input && !a && !b && !c);
        return 0;
    }
    /* Startup alone consumes bytes. Descriptor inspection and wrong-direction
     * operations below must never send a FILE or stream request. */
    assert(op == 0x24001 && f->boot.phase == 1);
    assert(cap == f->observed.input && a && b && b <= 16 && !c);
    if (f->again) {
        f->again = 0;
        return -11;
    }
    size_t count = (size_t)b;
    if (count > f->chunk)
        count = f->chunk;
    if (count > sizeof(f->raw) - f->offset)
        count = sizeof(f->raw) - f->offset;
    memcpy((void *)(uintptr_t)a, f->raw + f->offset, count);
    f->offset += count;
    return (int64_t)count;
}
static void check(const unsigned char raw[AEFD_STARTUP_BYTES], size_t chunk,
                  unsigned wrong)
{
    /* Inject observed slot2 generation1 memory/PID/PPID and a matching-shaped
     * Owner RPC pair. These are host observations, not native delegation. */
    struct fixture f = {.observed = {UINT64_C(0x40000103), UINT64_C(0xd1020101),
                                     UINT64_C(0xd1030102)},
                        .chunk = chunk,
                        .pid = 10,
                        .parent = 9,
                        .again = 1};
    memcpy(f.raw, raw, sizeof(f.raw));
    if (wrong == 1)
        f.observed.memory = UINT64_C(0x40000203);
    if (wrong == 2)
        f.pid = 17;
    if (wrong == 3)
        f.parent = 16;
    if (wrong == 4)
        f.raw[56] = 0; /* Zero file-description generation. */
    int64_t status = aefd_startup_start(&f.boot, call, &f, f.observed);
    assert(f.blocks == f.restores);
    assert(!memcmp(f.boot.scratch, (unsigned char[AEFD_STARTUP_BYTES]){0},
                   AEFD_STARTUP_BYTES));
    if (wrong) {
        assert(status == -22 && f.boot.phase == 3 && f.closes == 2);
        assert(!f.boot.context.state);
        return;
    }
    assert(status == 0 && f.boot.phase == 2 && !f.closes);
    assert(f.boot.identity.slot == 2 && f.boot.identity.epoch == 1);
    assert(f.boot.context.native.input == f.observed.input);
    assert(f.boot.context.native.output == f.observed.output);
    assert(!f.boot.context.native.factory);
    for (int fd = 0; fd < 16; ++fd) {
        struct aefd_binding binding = {0};
        unsigned rights = 99;
        int64_t result =
            aefd_context_describe(&f.boot.context, fd, &binding, &rights);
        if (fd == 4 || fd == 5) {
            assert(result == 0 && binding.kind == AEFD_BIND_PIPE);
            assert(binding.selector == (unsigned)fd && !binding.cloexec);
            assert(rights == (fd == 4 ? 2U : 1U));
        } else {
            assert(result == -9 && rights == 99);
        }
    }
    unsigned char byte = 0;
    assert(aefd_context_read(&f.boot.context, 4, &byte, 1) == -9);
    assert(aefd_context_write(&f.boot.context, 5, &byte, 1) == -9);
    assert(f.blocks == f.restores && !f.closes);
}
int main(int argc, char **argv)
{
    assert(argc == 2);
    unsigned char raw[AEFD_STARTUP_BYTES];
    FILE *file = fopen(argv[1], "rb");
    assert(file && fread(raw, 1, sizeof(raw), file) == sizeof(raw));
    assert(fgetc(file) == EOF && !ferror(file));
    assert(fclose(file) == 0);
    for (size_t chunk = 1; chunk <= 16; ++chunk)
        for (unsigned wrong = 0; wrong <= 4; ++wrong)
            check(raw, chunk, wrong);
    puts("PASS: 80 actual default304 C startup consumer cases; host calls, no "
         "IPC");
    return 0;
}
