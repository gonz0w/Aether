/* SPDX-License-Identifier: BSD-2-Clause */
#include "development-cc-format.h"
#include <assert.h>
#include <string.h>

static void seal(unsigned char *slot, unsigned length, unsigned main)
{
    memcpy(slot, "AETC0001", 8);
    slot[8] = (unsigned char)length;
    slot[9] = (unsigned char)(length >> 8);
    slot[10] = (unsigned char)main;
    slot[11] = (unsigned char)(main >> 8);
    uint32_t sum = aether_cc_checksum(slot, slot + 16, length);
    for (unsigned i = 0; i < 4; ++i)
        slot[12 + i] = (unsigned char)(sum >> (i * 8));
}

int main(void)
{
    unsigned char slot[AETHER_CC_SLOT_BYTES] = {0};
    unsigned entry = 12345;
    assert(!aether_cc_entry(slot, &entry) && entry == 12345);
    slot[16] = 0xc3;
    seal(slot, 1, 0);
    assert(aether_cc_entry(slot, &entry) && entry == 16);
    slot[7] = '2';
    assert(aether_cc_entry(slot, &entry) && entry == 16);
    slot[7] = '9';
    assert(!aether_cc_entry(slot, &entry));
    slot[7] = '1';
    for (unsigned i = 0; i < AETHER_CC_SLOT_BYTES; ++i) {
        slot[i] ^= 1;
        entry = 12345;
        assert(!aether_cc_entry(slot, &entry) && entry == 12345);
        slot[i] ^= 1;
    }
    memset(slot + 16, 0x90, AETHER_CC_CODE_BYTES);
    seal(slot, AETHER_CC_CODE_BYTES, AETHER_CC_CODE_BYTES - 1);
    assert(aether_cc_entry(slot, &entry) && entry == AETHER_CC_SLOT_BYTES - 1);
    seal(slot, 0, 0);
    assert(!aether_cc_entry(slot, &entry));
    seal(slot, 1, 1);
    assert(!aether_cc_entry(slot, &entry));
    slot[8] = 0xff;
    slot[9] = 0xff;
    assert(!aether_cc_entry(slot, &entry));
    return 0;
}
