/* SPDX-License-Identifier: BSD-2-Clause */
/* Scripted XCB replies. No server, terminal or X authority is needed. */
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>
#include "terminal-ewmh.h"

enum { ROOT = 10, WM, FIRST, SECOND, FRAME_A, FRAME_B };
enum { CHECK = 101, NAME, UTF8, SUPPORTED, LIST, STACK, ACTIVE };
static const char *const names[] = {
    "_NET_SUPPORTING_WM_CHECK", "_NET_WM_NAME", "UTF8_STRING",
    "_NET_SUPPORTED", "_NET_CLIENT_LIST", "_NET_CLIENT_LIST_STACKING",
    "_NET_ACTIVE_WINDOW"
};
enum fault { OK, SELF_LINK, WRONG_NAME, ABSENT, DUPLICATE, REVERSED, FOCUS,
             TRUNCATED, WRONG_FORMAT, BAD_PARENT, WRONG_TYPE, SHORT_REPLY, NO_REPLY };
static enum fault fault;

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
int main(void)
{
    assert(ewmh_snapshot(NULL, ROOT, SECOND) == 63);
    unsigned bits[] = {0, 1, 2, 4, 8, 16, 32, 8, 8, 16, 8, 8, 1};
    for (fault = SELF_LINK; fault <= NO_REPLY; ++fault)
        assert(!(ewmh_snapshot(NULL, ROOT, SECOND) & bits[fault]));
    return 0;
}
