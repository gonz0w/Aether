/* SPDX-License-Identifier: BSD-2-Clause */
#include "live_seat.h"

size_t live_seat_peer_bytes(void)
{
    return sizeof(struct live_seat_peer);
}

int live_seat_start(struct live_seat_peer *peer, _Atomic uint32_t *request)
{
    *peer = (struct live_seat_peer){0};
    return aether_producer_init(&peer->producer, request);
}

int live_seat_publish(struct live_seat_peer *peer, _Atomic uint32_t *request,
                      _Atomic uint32_t *pixels,
                      const _Atomic uint32_t *response,
                      const unsigned char *image, size_t stride)
{
    return aether_producer_present(&peer->producer, request, pixels, response,
                                   image, stride);
}

int live_seat_events(struct live_seat_peer *peer, _Atomic uint32_t *request,
                     const _Atomic uint32_t *response,
                     aether_event emit, void *context)
{
    return aether_producer_input(&peer->producer, request, response,
                                 &peer->input, emit, context);
}

int live_seat_inject(_Atomic uint32_t *request, enum live_seat_fault fault)
{
    /* Publish malformed metadata as the very first frame. Changing an
     * already-published frame races the service's acquire load. */
    uint32_t sequence = __c11_atomic_load(request, __ATOMIC_ACQUIRE);
    if (fault == LIVE_SEAT_BAD_CONSUMED) {
        if (!sequence)
            return -1;
        __c11_atomic_store(request + 7, UINT32_MAX, __ATOMIC_RELEASE);
        return 0;
    }
    if (sequence)
        return -1;
    if (fault >= LIVE_SEAT_WIDTH && fault <= LIVE_SEAT_EXTENT) {
        __c11_atomic_store(request + 2 + fault, UINT32_MAX, __ATOMIC_RELAXED);
    } else if (fault == LIVE_SEAT_OLD_GENERATION) {
        __c11_atomic_store(request + 1, 0, __ATOMIC_RELAXED);
    } else if (fault != LIVE_SEAT_SKIP_FRAME) {
        return -1;
    }
    __c11_atomic_store(request, fault == LIVE_SEAT_SKIP_FRAME ? 2 : 1, __ATOMIC_RELEASE);
    return 0;
}
