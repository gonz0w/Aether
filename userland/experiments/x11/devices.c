/* SPDX-License-Identifier: BSD-2-Clause */
#include <dix-config.h>
#include <stdint.h>
#include <X11/X.h>
#include <X11/Xproto.h>
#include "inputstr.h"
#include "scrnintstr.h"
#include "pixmapstr.h"
#include "dix.h"
#include "os.h"
#include "mi.h"
#ifndef AETHER_DISPLAY_SERVICE
#include "../../../user/native-memory/adapter.h"
#endif
#include "devices-input.h"
#ifdef AETHER_DISPLAY_SERVICE
#include "display-producer.h"
static struct aether_producer producer;
#define DISPLAY_OUT ((_Atomic uint32_t *)(uintptr_t)0x02200000)
#define DISPLAY_PIXELS ((_Atomic uint32_t *)(uintptr_t)0x02201000)
#define DISPLAY_RESPONSE ((const _Atomic uint32_t *)(uintptr_t)0x0224c000)
#endif
unsigned long aether_input_token;
extern void aether_stage(unsigned);
static DeviceIntPtr pointer_device, keyboard;
static ValuatorMask *axes;
static struct aether_input input;
#ifndef AETHER_DISPLAY_SERVICE
static int presented, cleared;
#endif
static void event(void *unused, int kind, int a, int b)
{
    (void)unused;
    if (kind == 1)
        QueueKeyboardEvents(keyboard, b ? KeyPress : KeyRelease, a);
    else {
        valuator_mask_zero(axes);
        if (kind == 2) {
            valuator_mask_set(axes, 0, a);
            valuator_mask_set(axes, 1, b);
        }
        QueuePointerEvents(pointer_device,
                           kind == 2 ? MotionNotify
                           : b       ? ButtonPress
                                     : ButtonRelease,
                           kind == 2 ? 0 : a, POINTER_RELATIVE, axes);
    }
    mieqProcessInputEvents();
}
static void present(void)
{
    if (screenInfo.numScreens != 1)
        return;
    ScreenPtr screen = screenInfo.screens[0];
    PixmapPtr pix = screen->GetScreenPixmap(screen);
    if (!pix || !pix->devPrivate.ptr || pix->drawable.width != 320 ||
        pix->drawable.height != 240 || pix->drawable.depth != 24 ||
        pix->drawable.bitsPerPixel != 32 || pix->devKind < 1280)
        return;
#ifdef AETHER_DISPLAY_SERVICE
    if (aether_producer_present(&producer, DISPLAY_OUT, DISPLAY_PIXELS,
            DISPLAY_RESPONSE, pix->devPrivate.ptr, (size_t)pix->devKind) < 0)
        FatalError("Aether display publication failed");
#else
    volatile uint32_t *fb = (volatile uint32_t *)(uintptr_t)0x02000000;
    if (!cleared) {
        for (unsigned i = 0; i < 800 * 600; i++)
            fb[i] = 0x211e19U;
        cleared = 1;
    }
    for (unsigned y = 0; y < 240; y++) {
        const uint32_t *row =
            (const uint32_t *)((const unsigned char *)pix->devPrivate.ptr +
                               y * (unsigned)pix->devKind);
        for (unsigned x = 0; x < 320; x++) {
            unsigned at = (60 + 2 * y) * 800 + 80 + 2 * x;
            uint32_t value = row[x] & 0xffffffU;
            if (fb[at] != value) {
                fb[at] = value;
                fb[at + 1] = value;
                fb[at + 800] = value;
                fb[at + 801] = value;
            }
        }
    }
    if (!presented) {
        for (unsigned y = 0; y < 16; y++)
            for (unsigned x = 0; x < 16; x++) {
                uint32_t want =
                    x >= 10 && x < 14 && y >= 10 && y < 14 ? 0xffffffU : 0;
                unsigned at = (60 + 2 * y) * 800 + 80 + 2 * x;
                if (fb[at] != want || fb[at + 1] != want ||
                    fb[at + 800] != want || fb[at + 801] != want)
                    return;
            }
        presented = 1;
        aether_stage(115);
    }
#endif
}
static void block(void *data, void *timeout)
{
    (void)data;
#ifdef AETHER_DISPLAY_SERVICE
    if (aether_producer_input(&producer, DISPLAY_OUT, DISPLAY_RESPONSE,
            &input, event, NULL) < 0)
        FatalError("Aether display input failed");
#else
    for (unsigned i = 0; i < 64; i++) {
        long raw = memtrap(0x28016, aether_input_token, 0, 0, 0);
        if (raw < 0)
            break;
        aether_raw(&input, (unsigned)raw, event, NULL);
    }
#endif
    present();
    AdjustWaitForDelay(timeout, 10);
}
static void wakeup(void *data, int result)
{
    (void)data;
    (void)result;
}
void aether_devices_init(DeviceIntPtr p, DeviceIntPtr k)
{
    pointer_device = p;
    keyboard = k;
    axes = valuator_mask_new(2);
#ifdef AETHER_DISPLAY_SERVICE
    if (aether_input_token)
        FatalError("Aether display producer has device authority");
    if (aether_producer_init(&producer, DISPLAY_OUT))
        FatalError("Aether display producer generation failed");
#endif
    if (!p || !k || !axes ||
#ifndef AETHER_DISPLAY_SERVICE
        !aether_input_token ||
#endif
        !RegisterBlockAndWakeupHandlers(block, wakeup, NULL))
        FatalError("Aether device initialization failed");
}
