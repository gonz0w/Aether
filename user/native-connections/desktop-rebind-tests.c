/* SPDX-License-Identifier: BSD-2-Clause */
#include <assert.h>
#include <stddef.h>
#include <string.h>

int copy_rebind(unsigned long, unsigned long, unsigned long, unsigned long *,
                unsigned long *, unsigned long);
static size_t words[34];
size_t *desktop_test_auxv = words;
static int wrong_tid;
long memtrap(unsigned long op, unsigned long cap, unsigned long a,
             unsigned long b, unsigned long c)
{
    assert(!a && !b && !c);
    switch (op) {
    case 0x10027: return 10;
    case 0x1006e: return 9;
    case 0x22000: return cap == 11 ? 42 : -13;
    case 0x24001: return cap == 12 ? 0 : -9;
    case 0x24002: return cap == 13 ? 0 : -9;
    case 0x28007: return cap == 14 && !wrong_tid ? 10 : -13;
    default: assert(0); return -1;
    }
}

int main(void)
{
    const size_t initial[] = {3, 0, 4, 0, 5, 0, 6, 0, 9, 0, 11, 0, 12, 0,
        13, 0, 14, 0, 23, 0, 25, 0, 31, 0, 0xa000, 1, 0xa001, 2,
        0xa002, 3, 0xa006, 4, 0, 0};
    _Static_assert(sizeof(initial) == sizeof(words), "AT_NULL at index 16");
    for (int test = 0; test < 6; ++test) {
        memcpy(words, initial, sizeof(words));
        unsigned long reader = 2, writer = 3;
        if (test == 0) words[32] = 1;
        if (test == 1) words[30] = 0xa000;
        if (test == 2) words[30] = 0;
        if (test == 3) words[27] = 9;
        wrong_tid = test == 4;
        size_t before[34];
        memcpy(before, words, sizeof(words));
        int result = copy_rebind(11, 12, 13, &reader, &writer, 14);
        if (test == 5) {
            assert(result && reader == 12 && writer == 13);
            for (int i = 0; i < 4; ++i)
                assert(words[25 + 2*i] == (size_t)(11 + i));
        } else {
            assert(!result && reader == 2 && writer == 3);
            assert(!memcmp(before, words, sizeof(words)));
        }
    }
    return 0;
}
