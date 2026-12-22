/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DISPLAY_PRODUCER_H
#define AETHER_DISPLAY_PRODUCER_H
#include <stddef.h>
#include <stdint.h>
#include "devices-input.h"
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error display wire requires little endian
#endif
_Static_assert(sizeof(_Atomic uint32_t) == 4 && __atomic_always_lock_free(4, 0),
               "display words must be lock-free aligned u32");
struct aether_producer {
    uint32_t generation, sequence, acknowledged, consumed, produced;
    int ready;
};
static int aether_producer_init(struct aether_producer *p, _Atomic uint32_t *out)
{
    uint32_t generation = __c11_atomic_load(out + 1, __ATOMIC_ACQUIRE);
    if (p->generation || (generation < 1 || generation > 8))
        return -1;
    static const uint32_t header[8] = {
        0, 1, 320, 240, 1280, 0x34325258, 307200, 0
    };
    for (unsigned i = 0; i < 8; ++i)
        if (i != 1)
            __c11_atomic_store(out + i, header[i], __ATOMIC_RELAXED);
    p->generation = generation;
    return 0;
}
/* Only the separate display service writes response. Generation zero is
 * permitted until that service initializes the mapping. */
static int aether_producer_response(struct aether_producer *p,
                                     const _Atomic uint32_t *response)
{
    if (p->generation < 1 || p->generation > 8)
        return -1;
    uint32_t generation = __c11_atomic_load(response + 1, __ATOMIC_ACQUIRE);
    if (!generation) {
        if (p->ready || __c11_atomic_load(response, __ATOMIC_ACQUIRE) ||
            __c11_atomic_load(response + 2, __ATOMIC_ACQUIRE))
            return -1;
        return 0;
    }
    if (generation != p->generation)
        return -1;
    uint32_t ack = __c11_atomic_load(response, __ATOMIC_ACQUIRE);
    uint32_t produced = __c11_atomic_load(response + 2, __ATOMIC_ACQUIRE);
    if (ack < p->acknowledged || ack > p->sequence || produced < p->produced ||
        produced < p->consumed || produced - p->consumed > 64)
        return -1;
    p->ready = 1;
    p->acknowledged = ack;
    p->produced = produced;
    return 1;
}
/* Zero means one immutable frame is still in flight. The next block samples
 * the then-current software pixmap, so no deferred pixel pointer is retained. */
static int aether_producer_present(struct aether_producer *p,
                                    _Atomic uint32_t *out,
                                    _Atomic uint32_t *pixels,
                                    const _Atomic uint32_t *response,
                                    const unsigned char *source, size_t stride)
{
    if (!source || (uintptr_t)source % 4 || stride % 4 ||
        stride < 1280 || stride > SIZE_MAX / 240 ||
        aether_producer_response(p, response) < 0)
        return -1;
    if (p->sequence != p->acknowledged)
        return 0;
    if (p->sequence == UINT32_MAX)
        return -1;
    for (unsigned y = 0; y < 240; ++y) {
        const uint32_t *row = (const uint32_t *)(source + y * stride);
        for (unsigned x = 0; x < 320; ++x)
            __c11_atomic_store(pixels + y * 320 + x, row[x] & 0xffffffU,
                                  __ATOMIC_RELAXED);
    }
    __c11_atomic_store(out, ++p->sequence, __ATOMIC_RELEASE);
    return 1;
}
static int aether_producer_input(struct aether_producer *p,
                                  _Atomic uint32_t *out,
                                  const _Atomic uint32_t *response,
                                  struct aether_input *input,
                                  aether_event emit, void *ctx)
{
    int ready = aether_producer_response(p, response);
    if (ready <= 0)
        return ready;
    uint32_t count = p->produced - p->consumed;
    /* Validate the complete bounded batch before delivering any event. The
     * service cannot recycle its entries until consumed is published. */
    for (uint32_t i = 0; i < count; ++i) {
        uint32_t raw = __c11_atomic_load(response + 16 +
                            ((p->consumed + i) % 64), __ATOMIC_RELAXED);
        if (raw < 0x100 || raw > 0x2ff)
            return -1;
    }
    for (uint32_t i = 0; i < count; ++i) {
        uint32_t raw = __c11_atomic_load(response + 16 +
                            ((p->consumed + i) % 64), __ATOMIC_RELAXED);
        aether_raw(input, raw, emit, ctx);
    }
    p->consumed = p->produced;
    __c11_atomic_store(out + 7, p->consumed, __ATOMIC_RELEASE);
    return 1;
}
#endif
