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

static void word(unsigned char *p, unsigned value)
{
    p[0] = (unsigned char)value;
    p[1] = (unsigned char)(value >> 8);
}

static void checked(unsigned char *slot, unsigned length, unsigned main, int valid)
{
    seal(slot, length, main);
    slot[7] = '3';
    struct aether_cc_layout layout = {12345, 0, 0};
    assert(aether_cc_layout(slot, AETHER_CC_DATA_DELTA, &layout) == valid);
    assert(layout.entry == (valid ? main + 24 : 12345));
}

int main(void)
{
    unsigned char slot[AETHER_CC_SLOT_BYTES] = {0};
    struct aether_cc_layout layout;
    unsigned char *old = slot + AETHER_CC_SLOT_BYTES - AETHER_CC_LEGACY_BYTES;
    assert(!aether_cc_layout(slot, 0, &layout));
    old[16] = 0xc3;
    seal(old, 1, 0);
    assert(aether_cc_layout(slot, 0, &layout) && layout.entry == sizeof slot - AETHER_CC_LEGACY_BYTES + 16);
    old[7] = '2';
    assert(aether_cc_layout(slot, 0, &layout) && layout.entry == sizeof slot - AETHER_CC_LEGACY_BYTES + 16);
    for (unsigned i = 0; i < sizeof slot; ++i) {
        slot[i] ^= 1;
        assert(!aether_cc_layout(slot, 0, &layout));
        slot[i] ^= 1;
    }
    seal(old, 4080, 4079);
    assert(aether_cc_layout(slot, 0, &layout) && layout.entry == sizeof slot - 1);
    memset(slot, 0, sizeof slot);
    word(slot + 16, 5000);
    word(slot + 18, 4);
    word(slot + 20, 65532);
    word(slot + 22, AETHER_CC_DATA_DELTA / 16);
    slot[24 + 5000] = 7;
    checked(slot, 5012, 4999, 1);
    assert(aether_cc_layout(slot, AETHER_CC_DATA_DELTA, &layout));
    assert(layout.initialized == 4 && slot[layout.initial] == 7);
    assert(!aether_cc_layout(slot, AETHER_CC_DATA_DELTA + 16, &layout));
    for (unsigned i = 0; i < sizeof slot; i += 97) {
        slot[i] ^= 1;
        assert(!aether_cc_layout(slot, AETHER_CC_DATA_DELTA, &layout));
        slot[i] ^= 1;
    }
    checked(slot, 5012, 5000, 0);
    checked(slot, 5013, 0, 0);
    word(slot + 20, 65533);
    checked(slot, 5012, 0, 0);
    word(slot + 18, 0);
    word(slot + 16, AETHER_CC_CODE_BYTES - 8);
    checked(slot, AETHER_CC_CODE_BYTES, AETHER_CC_CODE_BYTES - 9, 1);
    word(slot + 8, 0xffff);
    assert(!aether_cc_layout(slot, AETHER_CC_DATA_DELTA, &layout));
    return 0;
}
