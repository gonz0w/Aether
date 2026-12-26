/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DEVICES_INPUT_H
#define AETHER_DEVICES_INPUT_H
#include <stdint.h>
struct aether_input {
    uint8_t prefix, pause, mouse_used, packet[3], buttons, keys[256];
};
/* kind 1 key, 2 motion, 3 button. The caller owns state and serialized
 * delivery. */
typedef void (*aether_event)(void *, int, int, int);
static void aether_raw(struct aether_input *s, unsigned raw, aether_event emit,
                       void *ctx)
{
    if ((raw & ~255U) == 0x100) {
        unsigned byte = raw & 255;
        if (s->pause) {
            --s->pause;
            return;
        }
        if (byte == 0xe1) {
            s->pause = 5;
            s->prefix = 0;
            return;
        }
        if (byte == 0xe0) {
            s->prefix = 1;
            return;
        }
        unsigned scan = byte & 127, key = 0;
        if (s->prefix) {
            switch (scan) {
            case 0x1c:
                key = 104;
                break;
            case 0x1d:
                key = 105;
                break;
            case 0x35:
                key = 106;
                break;
            case 0x38:
                key = 108;
                break;
            case 0x47:
                key = 110;
                break;
            case 0x48:
                key = 111;
                break;
            case 0x49:
                key = 112;
                break;
            case 0x4b:
                key = 113;
                break;
            case 0x4d:
                key = 114;
                break;
            case 0x4f:
                key = 115;
                break;
            case 0x50:
                key = 116;
                break;
            case 0x51:
                key = 117;
                break;
            case 0x52:
                key = 118;
                break;
            case 0x53:
                key = 119;
                break;
            }
        } else if (scan && scan <= 0x58)
            key = scan + 8;
        s->prefix = 0;
        if (!key)
            return;
        unsigned down = !(byte & 128);
        if (s->keys[key] != down) {
            s->keys[key] = (uint8_t)down;
            emit(ctx, 1, (int)key, (int)down);
        }
    } else if ((raw & ~255U) == 0x200) {
        uint8_t b = (uint8_t)raw;
        if (!s->mouse_used && !(b & 8))
            return;
        s->packet[s->mouse_used++] = b;
        if (s->mouse_used != 3)
            return;
        s->mouse_used = 0;
        if (s->packet[0] & 0xc0)
            return;
        int dx = (int)s->packet[1] - ((s->packet[0] & 16) ? 256 : 0);
        int dy = (int)s->packet[2] - ((s->packet[0] & 32) ? 256 : 0);
        if (dx || dy)
            emit(ctx, 2, dx, -dy);
        unsigned buttons = s->packet[0] & 7;
        const unsigned map[3] = {1, 3, 2};
        for (unsigned i = 0; i < 3; i++)
            if ((buttons ^ s->buttons) & (1U << i))
                emit(ctx, 3, (int)map[i], !!(buttons & (1U << i)));
        s->buttons = (uint8_t)buttons;
    }
}
#endif
