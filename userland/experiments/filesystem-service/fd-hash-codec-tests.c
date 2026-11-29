/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-zsh-process.h"
#include <assert.h>
#include <stdio.h>

static void put32(unsigned char *p, unsigned n, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i)
        p[n + i] = (unsigned char)(value >> (i * 8));
}
static struct aefd_startup_auxv observed(unsigned slot, unsigned generation)
{
    return (struct aefd_startup_auxv){UINT64_C(0x40000000) | generation << 8 |
                                          (slot + 1),
                                      70 + slot * 2, 71 + slot * 2};
}
static void snapshot(unsigned char p[336], unsigned slot, unsigned generation,
                     unsigned parent, unsigned map, unsigned role)
{
    memset(p, 0, 336);
    memcpy(p, AEFD_STARTUP_MAGIC, 8);
    put32(p, 8, 1);
    put32(p, 12, 336);
    memcpy(p + 16, AEFD_IDENTITY_MAGIC, 8);
    put32(p, 24, 29);
    put32(p, 28, 7);
    put32(p, 32, slot);
    put32(p, 36, generation);
    put32(p, 40, parent);
    put32(p, 44, 1);
    memcpy(p + 48, AEFD_MAP_MAGIC, 8);
    aefd_put(p + 48, 1, map);
    aefd_put(p + 48, 2, 16);
    p[112] = AEFD_BIND_NULL;
    p[113] = 1;
    for (unsigned i = 1; i < 3; ++i) {
        p[112 + i * 4] = AEFD_BIND_TERMINAL;
        p[113 + i * 4] = (unsigned char)i;
        put32(p, 176 + i * 16, 0x7a000001 | i << 16);
        put32(p, 180 + i * 16, i);
        put32(p, 184 + i * 16, 2);
        put32(p, 188 + i * 16, 16);
    }
    put32(p, 296, role == 1 ? 0x76050001 : 0);
    for (unsigned i = 0; i < 4; ++i)
        put32(p, 304 + i * 4, 1000);
    put32(p, 320, role);
}
int main(void)
{
    unsigned char root[336], child[336], grandchild[336], tool[336], frame[672],
        args[272] = {0};
    struct aefd_zsh_snapshot out;
    snapshot(root, 1, 1, 7, 1, 1);
    snapshot(child, 2, 1, 9, 2, 1);
    snapshot(grandchild, 3, 1, 10, 3, 1);
    snapshot(tool, 3, 1, 10, 4, 2);
    assert(aefd_zsh_snapshot_decode(root, 336, observed(1, 1), 9, 7, &out));
    assert(aefd_zsh_snapshot_decode(child, 336, observed(2, 1), 10, 9, &out));
    assert(aefd_zsh_snapshot_decode(grandchild, 336, observed(3, 1), 11, 10,
                                    &out));
    assert(out.identity.epoch == 1 && out.generation == 3);
    assert(!aefd_zsh_snapshot_decode(grandchild, 336, observed(3, 2), 11, 10,
                                     &out));
    assert(!aefd_zsh_snapshot_decode(grandchild, 336, observed(3, 1), 18, 10,
                                     &out));
    assert(!aefd_zsh_snapshot_decode(grandchild, 336, observed(3, 1), 11, 9,
                                     &out));
    assert(aefd_zsh_fork_encode(frame, 368, child, observed(2, 1), 10, 9, 6));
    assert(aefd_zsh_child_match(frame, 368, observed(2, 1), 10, grandchild,
                                observed(3, 1), 11, &out));
    assert(!aefd_zsh_fork_encode(frame, 368, tool, observed(3, 1), 11, 10, 7));
    assert(aefd_zsh_snapshot_decode(tool, 336, observed(3, 1), 11, 10, &out));
    put32(tool, 296, 0x76050001);
    assert(!aefd_zsh_snapshot_decode(tool, 336, observed(3, 1), 11, 10, &out));
    aefd_put(args, 0, 2);
    memcpy(args + 16, "dirname", 8);
    memcpy(args + 48, "mk/verify-metadata.sh", 22);
    assert(aefd_zsh_exec_encode(frame, 672, grandchild, observed(3, 1), 11, 10,
                                8, "/pkg/bin/dirname", args));
    uint64_t sequence = 0;
    assert(aefd_zsh_exec_decode(frame, 672, observed(3, 1), 11, 10, 3, &out,
                                &sequence));
    assert(sequence == 8);
    unsigned char receipt[32];
    int64_t result = 0;
    assert(aefd_zsh_receipt_encode(receipt, "AEZFR001", 5, 11));
    assert(aefd_zsh_receipt_decode(receipt, "AEZFR001", 5, &result) &&
           result == 11);
    assert(aefd_zsh_receipt_encode(receipt, "AEZFR001", 5, 12));
    assert(!aefd_zsh_receipt_encode(receipt, "AEZFR001", 5, 13));
    puts("HASH_CODEC_PASS");
}
