/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DEVELOPMENT_CC_FORMAT_H
#define AETHER_DEVELOPMENT_CC_FORMAT_H
#include <stddef.h>
#include <stdint.h>

#define AETHER_CC_SLOT_BYTES 4096U
#define AETHER_CC_HEADER_BYTES 16U
#define AETHER_CC_CODE_BYTES (AETHER_CC_SLOT_BYTES - AETHER_CC_HEADER_BYTES)

static inline unsigned aether_cc_u16(const unsigned char *p)
{
    return (unsigned)p[0] | (unsigned)p[1] << 8;
}

static inline uint32_t aether_cc_checksum(const unsigned char *header,
                                         const unsigned char *code, size_t size)
{
    uint32_t sum = UINT32_C(2166136261);
    for (unsigned i = 8; i < 12; ++i)
        sum = (sum ^ header[i]) * UINT32_C(16777619);
    for (size_t i = 0; i < size; ++i)
        sum = (sum ^ code[i]) * UINT32_C(16777619);
    return sum;
}

/* The slot is a complete immutable RX borrow. Publish an offset only after
 * validating its header, bounded code, checksum and entire zero-filled tail. */
static inline int aether_cc_entry(const unsigned char *slot, unsigned *entry)
{
    static const unsigned char magic[7] = {'A', 'E', 'T', 'C', '0', '0', '0'};
    if (slot[7] != '1' && slot[7] != '2')
        return 0;
    for (unsigned i = 0; i < sizeof magic; ++i)
        if (slot[i] != magic[i])
            return 0;
    unsigned length = aether_cc_u16(slot + 8), main = aether_cc_u16(slot + 10);
    if (!length || length > AETHER_CC_CODE_BYTES || main >= length)
        return 0;
    uint32_t expected = (uint32_t)slot[12] | (uint32_t)slot[13] << 8 |
                        (uint32_t)slot[14] << 16 | (uint32_t)slot[15] << 24;
    if (aether_cc_checksum(slot, slot + AETHER_CC_HEADER_BYTES, length) != expected)
        return 0;
    for (unsigned i = AETHER_CC_HEADER_BYTES + length; i < AETHER_CC_SLOT_BYTES; ++i)
        if (slot[i])
            return 0;
    *entry = AETHER_CC_HEADER_BYTES + main;
    return 1;
}
#endif
