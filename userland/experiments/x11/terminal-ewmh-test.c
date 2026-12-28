/* SPDX-License-Identifier: BSD-2-Clause */
/* Scripted XCB replies. No server, terminal or X authority is needed. */
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>
#include "terminal-ewmh.h"

enum { ROOT = 10, WM, FIRST, SECOND, FRAME_A, FRAME_B };
enum { CHECK = 101, NAME, UTF8, SUPPORTED, LIST, STACK, ACTIVE, COUNT, CURRENT, GEOMETRY, VIEWPORT, WORKAREA, EXTENTS };
static const char *const names[] = {
    "_NET_SUPPORTING_WM_CHECK", "_NET_WM_NAME", "UTF8_STRING",
    "_NET_SUPPORTED", "_NET_CLIENT_LIST", "_NET_CLIENT_LIST_STACKING",
    "_NET_ACTIVE_WINDOW", "_NET_NUMBER_OF_DESKTOPS", "_NET_CURRENT_DESKTOP",
    "_NET_DESKTOP_GEOMETRY", "_NET_DESKTOP_VIEWPORT", "_NET_WORKAREA",
    "_NET_FRAME_EXTENTS"
};
enum fault { OK, SELF_LINK, WRONG_NAME, ABSENT, DUPLICATE, REVERSED, FOCUS,
             TRUNCATED, WRONG_FORMAT, BAD_PARENT, WRONG_TYPE, SHORT_REPLY, NO_REPLY };
static enum fault fault;
#ifdef AETHER_EWMH_GEOMETRY
static unsigned geometry_fault;
#endif

xcb_intern_atom_cookie_t xcb_intern_atom(xcb_connection_t *c, uint8_t only,
                                        uint16_t size, const char *name)
{
    (void)c;
    assert(only);
    if (size == 7 && !memcmp(name, "WM_NAME", 7))
        return (xcb_intern_atom_cookie_t){XCB_ATOM_WM_NAME};
    for (unsigned i = 0; i < sizeof names / sizeof names[0]; ++i)
        if (strlen(names[i]) == size && !memcmp(name, names[i], size))
            return (xcb_intern_atom_cookie_t){CHECK + i};
    abort();
}
xcb_intern_atom_reply_t *xcb_intern_atom_reply(xcb_connection_t *c,
    xcb_intern_atom_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    xcb_intern_atom_reply_t *r = calloc(1, sizeof *r);
    r->atom = cookie.sequence;
    return r;
}

xcb_get_property_cookie_t xcb_get_property(xcb_connection_t *c, uint8_t del,
    xcb_window_t w, xcb_atom_t prop, xcb_atom_t type, uint32_t offset, uint32_t length)
{
    (void)c;
    (void)type;
    assert(!del && !offset && length && length <= 1024);
    return (xcb_get_property_cookie_t){w * 256 + prop};
}
xcb_get_property_reply_t *xcb_get_property_reply(xcb_connection_t *c,
    xcb_get_property_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    unsigned w = cookie.sequence / 256, prop = cookie.sequence % 256;
    if (fault == NO_REPLY)
        return NULL;
    xcb_get_property_reply_t *r = calloc(1, sizeof *r + 32);
    uint32_t *words = (void *)(r + 1);
    r->type = XCB_ATOM_WINDOW;
    r->format = 32;
    r->value_len = 1;
    switch (prop) {
    case CHECK:
        words[0] = fault == SELF_LINK && w == WM ? ROOT : WM;
        break;
    case NAME:
        assert(w == WM);
        r->type = UTF8;
        r->format = 8;
        r->value_len = 5;
        memcpy(words, fault == WRONG_NAME ? "FVWM2" : "FVWM3", 5);
        break;
    case SUPPORTED:
        r->type = XCB_ATOM_ATOM;
        r->value_len = fault == ABSENT ? 4 : 5;
        memcpy(words, (uint32_t[]){SUPPORTED, LIST, STACK, CHECK, ACTIVE}, 20);
        break;
    case LIST:
    case STACK:
        r->value_len = 2;
        words[0] = FIRST;
        words[1] = SECOND;
        if (prop == LIST) {
            if (fault == DUPLICATE)
                words[0] = SECOND;
            if (fault == TRUNCATED)
                r->bytes_after = 4;
            if (fault == WRONG_FORMAT)
                r->format = 8;
            if (fault == WRONG_TYPE)
                r->type = XCB_ATOM_CARDINAL;
        } else if (fault == REVERSED) {
            words[0] = SECOND;
            words[1] = FIRST;
        }
        break;
    case ACTIVE:
        words[0] = SECOND;
        break;
#ifdef AETHER_EWMH_GEOMETRY
    case COUNT:
        r->type = XCB_ATOM_CARDINAL;
        words[0] = geometry_fault == 1 ? 17 : 2;
        break;
    case CURRENT:
        r->type = XCB_ATOM_CARDINAL;
        words[0] = 1;
        break;
    case GEOMETRY:
        r->type = XCB_ATOM_CARDINAL;
        r->value_len = 2;
        words[0] = geometry_fault == 2 ? 319 : 960;
        words[1] = 720;
        break;
    case VIEWPORT:
        r->type = XCB_ATOM_CARDINAL;
        r->value_len = geometry_fault == 3 ? 3 : 4;
        words[0] = geometry_fault == 4 ? 961 : 0;
        break;
    case WORKAREA:
        r->type = XCB_ATOM_CARDINAL;
        r->value_len = 8;
        words[2] = words[6] = geometry_fault == 5 ? 321 : 320;
        words[3] = words[7] = 240;
        break;
    case EXTENTS:
        r->type = XCB_ATOM_CARDINAL;
        r->value_len = 4;
        memcpy(words, (uint32_t[]){4,4,32,4}, 16);
        if (geometry_fault == 6)
            words[1] = 5;
        break;
#endif
    case XCB_ATOM_WM_NAME: {
        const char *title = w == FIRST ? "Aether Terminal" : "Aether Terminal 2";
        r->type = XCB_ATOM_STRING;
        r->format = 8;
        r->value_len = strlen(title);
        memcpy(words, title, r->value_len);
        break;
    }
    default:
        abort();
    }
    r->length = (r->value_len * (r->format / 8) + 3) / 4;
    if (prop == LIST && fault == SHORT_REPLY)
        r->length = 1;
    return r;
}

xcb_query_tree_cookie_t xcb_query_tree(xcb_connection_t *c, xcb_window_t w)
{
    (void)c;
    return (xcb_query_tree_cookie_t){w};
}
xcb_query_tree_reply_t *xcb_query_tree_reply(xcb_connection_t *c,
    xcb_query_tree_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    xcb_query_tree_reply_t *r = calloc(1, sizeof *r + 12);
    r->root = ROOT;
    switch (cookie.sequence) {
    case ROOT:
        r->length = r->children_len = 3;
        memcpy(r + 1, (uint32_t[]){FRAME_A, WM, FRAME_B}, 12);
        break;
    case FIRST:
        r->parent = FRAME_A;
        break;
    case SECOND:
        r->parent = fault == BAD_PARENT ? SECOND : FRAME_B;
        break;
    default:
        r->parent = ROOT;
    }
    return r;
}

xcb_get_input_focus_cookie_t xcb_get_input_focus(xcb_connection_t *c)
{
    (void)c;
    return (xcb_get_input_focus_cookie_t){1};
}
xcb_get_input_focus_reply_t *xcb_get_input_focus_reply(xcb_connection_t *c,
    xcb_get_input_focus_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)cookie;
    (void)error;
    xcb_get_input_focus_reply_t *r = calloc(1, sizeof *r);
    r->focus = fault == FOCUS ? FIRST : SECOND;
    return r;
}
#ifdef AETHER_EWMH_GEOMETRY
xcb_get_geometry_cookie_t xcb_get_geometry(xcb_connection_t *c, xcb_drawable_t w)
{
    (void)c;
    return (xcb_get_geometry_cookie_t){w};
}
xcb_get_geometry_reply_t *xcb_get_geometry_reply(xcb_connection_t *c,
    xcb_get_geometry_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    if (geometry_fault == 7)
        return NULL;
    xcb_get_geometry_reply_t *r = calloc(1, sizeof *r);
    r->root = ROOT;
    if (cookie.sequence == ROOT) {
        r->width = 320;
        r->height = 240;
    } else if (cookie.sequence == FRAME_B) {
        r->x = 20;
        r->y = 40;
        r->width = 268;
        r->height = 196;
    } else {
        assert(cookie.sequence == SECOND);
        r->width = 260;
        r->height = 160;
    }
    return r;
}
xcb_translate_coordinates_cookie_t xcb_translate_coordinates(xcb_connection_t *c,
    xcb_window_t src, xcb_window_t dst, int16_t x, int16_t y)
{
    (void)c;
    assert(src == SECOND && !x && !y);
    return (xcb_translate_coordinates_cookie_t){dst};
}
xcb_translate_coordinates_reply_t *xcb_translate_coordinates_reply(xcb_connection_t *c,
    xcb_translate_coordinates_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    xcb_translate_coordinates_reply_t *r = calloc(1, sizeof *r);
    r->same_screen = geometry_fault != 8;
    r->dst_x = cookie.sequence == ROOT ? 24 : 4;
    r->dst_y = cookie.sequence == ROOT ? 72 : 32;
    if (geometry_fault == 9 && cookie.sequence == ROOT)
        ++r->dst_x;
    return r;
}
#endif
int main(void)
{
    assert(ewmh_snapshot(NULL, ROOT, SECOND) == 63);
    unsigned bits[] = {0, 1, 2, 4, 8, 16, 32, 8, 8, 16, 8, 8, 1};
    for (fault = SELF_LINK; fault <= NO_REPLY; ++fault)
        assert(!(ewmh_snapshot(NULL, ROOT, SECOND) & bits[fault]));
#ifdef AETHER_EWMH_GEOMETRY
    fault = OK;
    assert(ewmh_geometry(NULL, ROOT, SECOND) == 960);
    unsigned geometry_bits[] = {0,64,128,128,128,256,512,128,512,512};
    for (geometry_fault = 1; geometry_fault <= 9; ++geometry_fault)
        assert(!(ewmh_geometry(NULL, ROOT, SECOND) & geometry_bits[geometry_fault]));
#endif
    return 0;
}
