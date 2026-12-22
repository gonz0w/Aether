/* SPDX-License-Identifier: BSD-2-Clause */
#include "wire.h"
#include <assert.h>
#include <string.h>
struct fixture {
    unsigned calls;
    unsigned mode;
};
static int exchange(void *raw, unsigned char b[32])
{
    struct fixture *f = raw;
    ++f->calls;
    memset(b, 0, 32);
    if (f->mode == 0)
        return 0; /* Unknown completion. */
    if (f->mode == 1)
        b[0] = 9; /* Unknown status. */
    if (f->mode == 2) {
        b[0] = AESP_AGAIN;
        b[16] = 1;
    }
    if (f->mode == 3)
        b[4] = 17; /* Excessive read count. */
    if (f->mode == 4)
        b[31] = 1; /* Unused reply bytes. */
    if (f->mode == 5)
        b[16] = 42; /* Nonzero tail for zero count. */
    return 1;
}
int main(void)
{
    for (unsigned mode = 0; mode < 6; ++mode) {
        struct fixture f = {.mode = mode};
        struct aesp_wire wire = {&f, exchange, 0};
        char buffer[16] = {0};
        struct aesp_request req = {AESP_READ, 1, buffer, sizeof buffer};
        struct aesp_reply out = {{123, 456}, 789};
        assert(aesp_wire_call(&wire, &req, &out) == -1);
        assert(wire.poisoned && out.handles[0] == 123 && out.count == 789 &&
               buffer[0] == 0);
        assert(aesp_wire_call(&wire, &req, &out) == -1 && f.calls == 1);
    }
    return 0;
}
