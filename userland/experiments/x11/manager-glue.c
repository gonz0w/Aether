/* SPDX-License-Identifier: BSD-2-Clause */
#include <X11/Xlib.h>
#include <unistd.h>
#include "libs/gravity.h"
extern int aether_desktop_main(void);
extern void gravity_resize(int, rectangle *, int, int) __attribute__((weak));
/* A closed development handoff. This function never returns a fake Display. */
Display *__wrap_XOpenDisplay(const char *name)
{
    if (!name || name[0] != ':' || name[1] != '0' || name[2])
        _exit(87);
    _exit(aether_desktop_main());
}
int aether_fvwm_geometry(int gravity, int x, int y, int w, int h, int dw,
                         int dh, int out[4])
{
    if (!out || gravity < 0 || gravity > 10 || x < -16384 || x > 16384 ||
        y < -16384 || y > 16384 || w <= 0 || w > 16384 || h <= 0 || h > 16384 ||
        dw < -16384 || dw > 16384 || dh < -16384 || dh > 16384 || w + dw <= 0 ||
        h + dh <= 0)
        return -1;
    if (!gravity_resize)
        return -1;
    rectangle r = {x, y, w, h};
    gravity_resize(gravity, &r, dw, dh);
    out[0] = r.x;
    out[1] = r.y;
    out[2] = r.width;
    out[3] = r.height;
    return 0;
}
