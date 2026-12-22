/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdio.h>
#include <X11/Xlib.h>
#include <X11/XKBlib.h>
#include <X11/keysym.h>
#include <X11/extensions/XKM.h>
#include <X11/extensions/XKBfile.h>
int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    FILE *f = fopen(argv[1], "rb");
    if (!f) return 2;
    XkbInitAtoms(NULL);
    XkbFileInfo info = {0};
    unsigned required = XkmSymbolsMask | XkmCompatMapMask | XkmTypesMask |
                        XkmKeyNamesMask | XkmVirtualModsMask;
    unsigned missing = XkmReadFile(f, required, XkmAllIndicesMask, &info);
    fclose(f);
    XkbDescPtr map = info.xkb;
    int bad = !map || (missing & required) || !map->map || !map->names;
    if (!bad) {
        fprintf(stderr, "map min=%u max=%u missing=%u symbols=%lx/%lx/%lx/%lx/%lx\n",
                map->min_key_code, map->max_key_code, missing,
                XkbKeySymEntry(map,38,0,0), XkbKeySymEntry(map,38,1,0),
                XkbKeySymEntry(map,24,0,0), XkbKeySymEntry(map,36,0,0),
                XkbKeySymEntry(map,65,0,0));
    } else fprintf(stderr, "load failed missing=%u map=%p\n", missing, (void*)map);
    if (!bad)
        bad = map->min_key_code != 8 || map->max_key_code != 255 ||
              XkbKeySymEntry(map, 38, 0, 0) != XK_a ||
              XkbKeySymEntry(map, 38, 1, 0) != XK_A ||
              XkbKeySymEntry(map, 24, 0, 0) != XK_q ||
              XkbKeySymEntry(map, 36, 0, 0) != XK_Return ||
              XkbKeySymEntry(map, 65, 0, 0) != XK_space;
    if (map) XkbFreeKeyboard(map, XkbAllComponentsMask, True);
    return bad ? 1 : 0;
}
