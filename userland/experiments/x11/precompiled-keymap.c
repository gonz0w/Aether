/* SPDX-License-Identifier: BSD-2-Clause */
/* This development build accepts one owner-supplied precompiled US keymap. */
#include <dix-config.h>
#include <stdio.h>
#include <string.h>
#include <X11/X.h>
#include <X11/Xproto.h>
#include <X11/extensions/XKM.h>
#include "inputstr.h"
#define XKBSRV_NEED_FILE_FUNCS
#include <xkbsrv.h>
#include "xkb.h"

XkbDescPtr XkbCompileKeymap(DeviceIntPtr device, XkbRMLVOSet *names)
{
    if (!device || !names || !names->rules || !names->model || !names->layout ||
        strcmp(names->rules, "evdev") || strcmp(names->model, "pc105") ||
        strcmp(names->layout, "us") || (names->variant && *names->variant) ||
        (names->options && *names->options))
        return NULL;
#ifdef AETHER_DESKTOP_RUNTIME
    extern FILE *aether_open_keymap(void);
    FILE *file = aether_open_keymap();
#else
    FILE *file = fopen("/usr/share/X11/xkb/aether-us.xkm", "rb");
#endif
    if (!file)
        return NULL;
    XkbDescPtr map = NULL;
    unsigned need = XkmSymbolsMask | XkmCompatMapMask | XkmTypesMask |
                    XkmKeyNamesMask | XkmVirtualModsMask;
    unsigned missing = XkmReadFile(file, need, XkmAllIndicesMask, &map);
    fclose(file);
#ifdef AETHER_DESKTOP_RUNTIME
    extern void aether_stage(unsigned);
    aether_stage(!map ? 130 : (missing & need) ? 256 + (missing & need) : 114);
#endif
    if (!map || (missing & need)) {
        if (map)
            XkbFreeKeyboard(map, 0, TRUE);
        return NULL;
    }
    return map;
}

XkbDescPtr XkbCompileKeymapFromString(DeviceIntPtr device, const char *keymap,
                                      int length)
{
    (void)device;
    (void)keymap;
    (void)length;
    return NULL;
}

unsigned XkbDDXLoadKeymapByNames(DeviceIntPtr device,
                                 XkbComponentNamesPtr names, unsigned want,
                                 unsigned need, XkbDescPtr *out, char *name,
                                 int size)
{
    (void)device;
    (void)names;
    (void)want;
    (void)need;
    if (out)
        *out = NULL;
    if (name && size > 0)
        *name = 0;
    return 0;
}
