/* SPDX-License-Identifier: BSD-2-Clause */
#include <assert.h>
#include <string.h>
#include "devices-input.h"
struct log {
    int n, e[20][3];
};
static void record(void *ctx, int kind, int a, int b)
{
    struct log *l = ctx;
    assert(l->n < 20);
    l->e[l->n][0] = kind;
    l->e[l->n][1] = a;
    l->e[l->n++][2] = b;
}
int main(void)
{
    struct aether_input s = {0};
    struct log l = {0};
    aether_raw(&s, 0x100 | 0x1e, record, &l);
    aether_raw(&s, 0x100 | 0x1e, record, &l);
    aether_raw(&s, 0x100 | 0x9e, record, &l);
    assert(l.n == 2 && l.e[0][0] == 1 && l.e[0][1] == 38 && l.e[0][2] == 1 &&
           l.e[1][1] == 38 && !l.e[1][2]);
    aether_raw(&s, 0x1e0, record, &l);
    aether_raw(&s, 0x14d, record, &l);
    aether_raw(&s, 0x1e0, record, &l);
    aether_raw(&s, 0x1cd, record, &l);
    assert(l.n == 4 && l.e[2][1] == 114 && l.e[2][2] == 1 && !l.e[3][2]);
    aether_raw(&s, 0x1e1, record, &l);
    for (int i = 0; i < 5; i++)
        aether_raw(&s, 0x11e, record, &l);
    assert(l.n == 4);
    aether_raw(&s, 0, record, &l);
    aether_raw(&s, 0x300, record, &l);
    aether_raw(&s, 0x1ff, record, &l);
    assert(l.n == 4);
    aether_raw(&s, 0x201, record, &l);
    assert(!s.mouse_used);
    aether_raw(&s, 0x229, record, &l);
    aether_raw(&s, 0x203, record, &l);
    assert(l.n == 4);
    aether_raw(&s, 0x2fc, record, &l);
    assert(l.n == 6 && l.e[4][0] == 2 && l.e[4][1] == 3 && l.e[4][2] == 4 &&
           l.e[5][0] == 3 && l.e[5][1] == 1 && l.e[5][2] == 1);
    aether_raw(&s, 0x208, record, &l);
    aether_raw(&s, 0x200, record, &l);
    aether_raw(&s, 0x200, record, &l);
    assert(l.n == 7 && l.e[6][1] == 1 && !l.e[6][2]);
    aether_raw(&s, 0x2c8, record, &l);
    aether_raw(&s, 0x27f, record, &l);
    aether_raw(&s, 0x27f, record, &l);
    assert(l.n == 7 && !s.mouse_used);
}
