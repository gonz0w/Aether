/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DEVELOPMENT_CC_FORMAT_H
#define AETHER_DEVELOPMENT_CC_FORMAT_H
#include <stddef.h>
#include <stdint.h>

#define AETHER_CC_SLOT_BYTES 65536U
#define AETHER_CC_LEGACY_BYTES 4096U
#define AETHER_CC_DATA_BYTES 65536U
#ifndef AETHER_CC_DATA_DELTA
/* Only host controls use this synthetic distance. The target compiler
 * receives the measured displacement of the sealed runner's RW array. */
#define AETHER_CC_DATA_DELTA 131072U
#endif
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

/* Validate the complete snapshot before publishing any offsets. Legacy
 * records end at the original distance from the libc jump table. */
struct aether_cc_layout {
    unsigned entry, initial, initialized;
};

static inline int aether_cc_layout(const unsigned char *slot, uintptr_t delta,
                                   struct aether_cc_layout *out)
{
    unsigned start = slot[0] ? 0 : AETHER_CC_SLOT_BYTES - AETHER_CC_LEGACY_BYTES;
    for (unsigned i = 0; i < start; ++i)
        if (slot[i]) return 0;
    const unsigned char *header = slot + start;
    static const unsigned char magic[7] = {'A', 'E', 'T', 'C', '0', '0', '0'};
    for (unsigned i = 0; i < sizeof magic; ++i)
        if (header[i] != magic[i]) return 0;
    unsigned length = aether_cc_u16(header + 8), main = aether_cc_u16(header + 10);
    if (!length || length > AETHER_CC_CODE_BYTES - start) return 0;
    const unsigned char *payload = header + AETHER_CC_HEADER_BYTES;
    uint32_t expected = (uint32_t)header[12] | (uint32_t)header[13] << 8 |
                        (uint32_t)header[14] << 16 | (uint32_t)header[15] << 24;
    if (aether_cc_checksum(header, payload, length) != expected) return 0;
    for (unsigned i = start + AETHER_CC_HEADER_BYTES + length; i < AETHER_CC_SLOT_BYTES; ++i)
        if (slot[i]) return 0;
    if (start) {
        if ((header[7] != '1' && header[7] != '2') || main >= length) return 0;
        *out = (struct aether_cc_layout){start + AETHER_CC_HEADER_BYTES + main, 0, 0};
    } else {
        if (header[7] != '3' || length < 9) return 0;
        unsigned text = aether_cc_u16(payload), data = aether_cc_u16(payload + 2);
        unsigned bss = aether_cc_u16(payload + 4);
        if (main >= text || 8 + text + data != length || data + bss > AETHER_CC_DATA_BYTES ||
            !delta || aether_cc_u16(payload + 6) * 16U != delta) return 0;
        *out = (struct aether_cc_layout){24 + main, 24 + text, data};
    }
    return 1;
}
#endif
