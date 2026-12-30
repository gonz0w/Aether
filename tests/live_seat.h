/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_LIVE_SEAT_H
#define AETHER_LIVE_SEAT_H
#include "display-producer.h"

/* Caller owns this state and the three reviewed seat mappings. The helper
 * allocates nothing and does not acquire or widen a device grant. */
struct live_seat_peer {
    struct aether_producer producer;
    struct aether_input input;
};
enum live_seat_fault {
    LIVE_SEAT_WIDTH = 0,
    LIVE_SEAT_HEIGHT,
    LIVE_SEAT_STRIDE,
    LIVE_SEAT_FORMAT,
    LIVE_SEAT_EXTENT,
    LIVE_SEAT_OLD_GENERATION,
    LIVE_SEAT_SKIP_FRAME,
    LIVE_SEAT_BAD_CONSUMED
};
size_t live_seat_peer_bytes(void);
int live_seat_start(struct live_seat_peer *, _Atomic uint32_t *);
int live_seat_publish(struct live_seat_peer *, _Atomic uint32_t *,
                      _Atomic uint32_t *, const _Atomic uint32_t *,
                      const unsigned char *, size_t);
int live_seat_events(struct live_seat_peer *, _Atomic uint32_t *,
                     const _Atomic uint32_t *, aether_event, void *);
/* After seat attachment inject a first-frame fault before any publication.
 * BAD_CONSUMED instead follows one acknowledged frame. Retire after rejection. */
int live_seat_inject(_Atomic uint32_t *, enum live_seat_fault);
#endif
