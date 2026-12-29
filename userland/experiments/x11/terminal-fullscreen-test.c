/* SPDX-License-Identifier: BSD-2-Clause */
/* The manager queue dispatches after checked X sends, independently of reads. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>

enum { ROOT = 10, SELF, OTHER, SELF_FRAME, OTHER_FRAME,
       STATE = 101, FULL, MONITORS };
enum fault {
    GOOD, BAD_BASELINE, BAD_LIST, BAD_DESK, MISSING_ATOM, INITIAL_FULL,
    INITIAL_SELECTION, MALFORMED_STATE, MALFORMED_SELECTION, GEOMETRY_ERROR,
    BAD_EXTENTS, BAD_TRANSLATE, NO_SELECTION, INVALID_ACCEPTED, NO_ENTER,
    BAD_FULL_GEOMETRY, NO_EXIT, NO_RESTORE_GEOMETRY, PEER_CHANGED,
    SEND_ERROR, FLUSH_ERROR, CONNECTION_ERROR, POLL_ERROR, NULL_PROPERTY,
    OVERSIZE_PROPERTY, TRAILING_PROPERTY, WRONG_FORMAT, MISSING_SUPPORT
};
static enum fault fault;
static unsigned full, selected, bad_selection, exited;
static unsigned sent, dispatched, polls, checks;
struct request { xcb_atom_t property; uint32_t value; };
static struct request queue[16];
static struct { xcb_window_t window; xcb_atom_t property; } reading;

static xcb_atom_t ewmh_atom(xcb_connection_t *c, const char *name)
{
    (void)c;
    if (!strcmp(name, "_NET_WM_STATE")) return STATE;
    if (!strcmp(name, "_NET_WM_STATE_FULLSCREEN")) return FULL;
    assert(!strcmp(name, "_NET_WM_FULLSCREEN_MONITORS"));
    return fault == MISSING_ATOM ? 0 : MONITORS;
}

static unsigned ewmh_snapshot(xcb_connection_t *c, xcb_window_t root,
                               xcb_window_t self)
{
    (void)c;
    assert(root == ROOT && self == SELF);
    return fault == BAD_BASELINE ? 31 : 63;
}

static xcb_window_t ewmh_frame(xcb_connection_t *c, xcb_window_t root,
                               xcb_window_t window)
{
    (void)c;
    assert(root == ROOT && (window == SELF || window == OTHER));
    return window == SELF ? SELF_FRAME : OTHER_FRAME;
}

static unsigned ewmh_values(xcb_connection_t *c, xcb_window_t window,
                             const char *name, xcb_atom_t type,
                             uint32_t *values, unsigned capacity)
{
    (void)c;
    if (!strcmp(name, "_NET_CLIENT_LIST")) {
        assert(window == ROOT && type == XCB_ATOM_WINDOW && capacity == 2);
        values[0] = SELF;
        values[1] = fault == BAD_LIST ? SELF : OTHER;
        return 2;
    }
    if (!strcmp(name, "_NET_SUPPORTED")) {
        assert(window == ROOT && type == XCB_ATOM_ATOM && capacity == 128);
        values[0] = FULL;
        values[1] = MONITORS;
        return fault == MISSING_SUPPORT ? 1 : 2;
    }
    assert(type == XCB_ATOM_CARDINAL);
    if (!strcmp(name, "_NET_NUMBER_OF_DESKTOPS")) values[0] = 1;
    else if (!strcmp(name, "_NET_CURRENT_DESKTOP")) values[0] = 0;
    else if (!strcmp(name, "_NET_WM_DESKTOP")) {
        assert(window == SELF || window == OTHER);
        values[0] = fault == BAD_DESK && window == OTHER ? 1 : 0;
    } else if (!strcmp(name, "_NET_DESKTOP_VIEWPORT")) {
        assert(window == ROOT && capacity >= 2);
        values[0] = values[1] = 0;
        return 2;
    } else {
        assert(!strcmp(name, "_NET_FRAME_EXTENTS") && capacity >= 4);
        assert(window == SELF || window == OTHER);
        unsigned active = window == SELF && full;
        values[0] = values[1] = active ? 0 : 2;
        values[2] = active ? 0 : 28;
        values[3] = active ? 0 : 4;
        if (fault == BAD_EXTENTS) values[0] = 9;
        return 4;
    }
    return 1;
}

xcb_get_property_cookie_t xcb_get_property(xcb_connection_t *c, uint8_t remove,
    xcb_window_t window, xcb_atom_t property, xcb_atom_t type,
    uint32_t offset, uint32_t length)
{
    (void)c;
    assert(!remove && !offset && length <= 16 &&
           type == XCB_GET_PROPERTY_TYPE_ANY);
    assert(window == SELF || window == OTHER);
    assert(property == STATE || property == MONITORS);
    reading.window = window;
    reading.property = property;
    return (xcb_get_property_cookie_t){1};
}

xcb_get_property_reply_t *xcb_get_property_reply(xcb_connection_t *c,
    xcb_get_property_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)cookie;
    (void)error;
    if (fault == NULL_PROPERTY) return NULL;
    uint32_t data[4] = {0};
    unsigned n = 0, present = 0;
    xcb_atom_t type = XCB_ATOM_CARDINAL;
    if (reading.property == STATE) {
        type = XCB_ATOM_ATOM;
        present = 1;
        if (reading.window == SELF && full) data[n++] = FULL;
    } else if (reading.window == SELF && selected) {
        present = 1;
        n = 4;
        if (bad_selection) data[0] = UINT32_MAX;
    }
    xcb_get_property_reply_t *r = calloc(1, sizeof *r + n * 4);
    assert(r);
    r->response_type = 1;
    r->type = present ? type : XCB_NONE;
    r->format = present ? 32 : 0;
    r->length = r->value_len = n;
    memcpy(r + 1, data, n * 4);
    if ((fault == MALFORMED_STATE && reading.property == STATE) ||
        (fault == MALFORMED_SELECTION && reading.property == MONITORS)) {
        r->type = XCB_ATOM_STRING;
        r->format = 8;
    }
    if (fault == OVERSIZE_PROPERTY) r->value_len = 17;
    if (fault == TRAILING_PROPERTY) r->bytes_after = 4;
    if (fault == WRONG_FORMAT) r->format = 16;
    return r;
}

int xcb_get_property_value_length(const xcb_get_property_reply_t *r)
{
    return r->value_len * (r->format / 8);
}

void *xcb_get_property_value(const xcb_get_property_reply_t *r)
{
    return (void *)(r + 1);
}

xcb_get_geometry_cookie_t xcb_get_geometry(xcb_connection_t *c, xcb_drawable_t w)
{
    (void)c;
    assert(w >= ROOT && w <= OTHER_FRAME);
    return (xcb_get_geometry_cookie_t){w};
}

xcb_get_geometry_reply_t *xcb_get_geometry_reply(xcb_connection_t *c,
    xcb_get_geometry_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    if (fault == GEOMETRY_ERROR) return NULL;
    unsigned window = cookie.sequence;
    xcb_get_geometry_reply_t *r = calloc(1, sizeof *r);
    assert(r);
    r->root = ROOT;
    if (window == ROOT || ((window == SELF || window == SELF_FRAME) && full)) {
        r->width = 640;
        r->height = 480;
        if (window != ROOT && fault == BAD_FULL_GEOMETRY) --r->width;
    } else {
        unsigned frame = window == SELF_FRAME || window == OTHER_FRAME;
        unsigned peer = window == OTHER || window == OTHER_FRAME;
        r->x = frame ? (peer ? 30 : 10) : 2;
        r->y = frame ? (peer ? 72 : 20) : 28;
        r->width = frame ? 264 : 260;
        r->height = frame ? 192 : 160;
        if (exited && fault == NO_RESTORE_GEOMETRY && !peer) --r->width;
        if (exited && fault == PEER_CHANGED && peer) ++r->width;
    }
    return r;
}

xcb_translate_coordinates_cookie_t xcb_translate_coordinates(xcb_connection_t *c,
    xcb_window_t source, xcb_window_t target, int16_t x, int16_t y)
{
    (void)c;
    assert((source == SELF || source == OTHER) && !x && !y);
    assert(target == ROOT || target == SELF_FRAME || target == OTHER_FRAME);
    return (xcb_translate_coordinates_cookie_t){source * 256 + target};
}

xcb_translate_coordinates_reply_t *xcb_translate_coordinates_reply(
    xcb_connection_t *c, xcb_translate_coordinates_cookie_t cookie,
    xcb_generic_error_t **error)
{
    (void)c;
    (void)cookie;
    (void)error;
    xcb_translate_coordinates_reply_t *r = calloc(1, sizeof *r);
    assert(r);
    r->same_screen = 1;
    xcb_window_t source = cookie.sequence / 256, target = cookie.sequence % 256;
    unsigned active = source == SELF && full;
    if (!active) {
        r->dst_x = 2;
        r->dst_y = 28;
        if (target == ROOT) {
            r->dst_x += source == SELF ? 10 : 30;
            r->dst_y += source == SELF ? 20 : 72;
        }
    }
    if (fault == BAD_TRANSLATE) r->same_screen = 0;
    return r;
}

xcb_void_cookie_t xcb_send_event_checked(xcb_connection_t *c, uint8_t propagate,
    xcb_window_t root, uint32_t mask, const char *bytes)
{
    (void)c;
    const xcb_client_message_event_t *m = (const void *)bytes;
    assert(!propagate && root == ROOT &&
           mask == (XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT |
                    XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY));
    assert(m->response_type == XCB_CLIENT_MESSAGE && m->format == 32 &&
           m->window == SELF);
    if (m->type == MONITORS) {
        assert((!m->data.data32[0] || m->data.data32[0] == UINT32_MAX) &&
               !m->data.data32[1] && !m->data.data32[2] &&
               !m->data.data32[3] && m->data.data32[4] == 2);
    } else {
        assert(m->type == STATE && m->data.data32[0] <= 1 &&
               m->data.data32[1] == FULL && !m->data.data32[2] &&
               m->data.data32[3] == 2 && !m->data.data32[4]);
    }
    assert(sent < 16);
    queue[sent++] = (struct request){m->type, m->data.data32[0]};
    return (xcb_void_cookie_t){sent};
}

int xcb_flush(xcb_connection_t *c)
{
    (void)c;
    return fault == FLUSH_ERROR ? 0 : 1;
}

int xcb_connection_has_error(xcb_connection_t *c)
{
    (void)c;
    return fault == CONNECTION_ERROR;
}

xcb_generic_error_t *xcb_request_check(xcb_connection_t *c,
    xcb_void_cookie_t cookie)
{
    (void)c;
    (void)cookie;
    ++checks;
    return fault == SEND_ERROR ? calloc(1, sizeof(xcb_generic_error_t)) : NULL;
}

#include "terminal-fullscreen.h"

int poll(struct pollfd *fds, nfds_t nfds, int timeout)
{
    assert(!fds && !nfds && timeout == 10);
    ++polls;
    if (fault == POLL_ERROR) return -1;
    if (dispatched < sent) {
        struct request r = queue[dispatched++];
        if (r.property == MONITORS) {
            if (!r.value && fault != NO_SELECTION) selected = 1;
            if (r.value && fault == INVALID_ACCEPTED) bad_selection = 1;
        } else if (r.value) {
            if (fault != NO_ENTER) full = 1;
        } else if (fault != NO_EXIT) {
            full = 0;
            exited = 1;
        }
    }
    return 0;
}

static struct fullscreen_result run(enum fault selected_fault)
{
    fault = selected_fault;
    full = fault == INITIAL_FULL;
    selected = fault == INITIAL_SELECTION;
    bad_selection = exited = 0;
    sent = dispatched = polls = checks = 0;
    memset(queue, 0, sizeof queue);
    struct fullscreen_result r;
    xcb_key_press_event_t key = {.response_type = XCB_KEY_PRESS,
        .event = SELF, .root = ROOT, .same_screen = 1};
    fullscreen_observe(NULL, ROOT, SELF, &key, &r);
    assert(r.complete && sent <= 8 && polls <= 256);
    assert((fullscreen_bits(&r) & 255) == r.bits);
    return r;
}

int main(void)
{
    struct fullscreen_result r = run(GOOD);
    assert(r.bits == 255 && !r.stage && !r.failure && r.restored);
    assert(!full && selected && !bad_selection);
    assert(sent == 4 && dispatched == sent);
    assert(queue[0].property == MONITORS && !queue[0].value);
    assert(queue[1].property == MONITORS && queue[1].value == UINT32_MAX);
    assert(queue[2].property == STATE && queue[2].value == 1);
    assert(queue[3].property == STATE && !queue[3].value);
    assert(fullscreen_color(&r, 0, 0) == 0x010101 &&
           fullscreen_color(&r, 1, 3) == 0x010101);
    const struct { enum fault fault; unsigned stage; } cases[] = {
        {BAD_BASELINE, 1}, {BAD_LIST, 1}, {BAD_DESK, 1}, {MISSING_ATOM, 1},
        {INITIAL_FULL, 1}, {INITIAL_SELECTION, 1}, {MALFORMED_STATE, 1},
        {MALFORMED_SELECTION, 1}, {GEOMETRY_ERROR, 1}, {BAD_EXTENTS, 1},
        {BAD_TRANSLATE, 1}, {NO_SELECTION, 2}, {INVALID_ACCEPTED, 3},
        {NO_ENTER, 3}, {BAD_FULL_GEOMETRY, 4}, {NO_EXIT, 5},
        {NO_RESTORE_GEOMETRY, 6}, {PEER_CHANGED, 7}, {SEND_ERROR, 2},
        {FLUSH_ERROR, 2}, {CONNECTION_ERROR, 2}, {POLL_ERROR, 2},
        {NULL_PROPERTY, 1}, {OVERSIZE_PROPERTY, 1}, {TRAILING_PROPERTY, 1},
        {WRONG_FORMAT, 1}, {MISSING_SUPPORT, 1}
    };
    for (unsigned i = 0; i < sizeof cases / sizeof *cases; ++i) {
        r = run(cases[i].fault);
        assert(r.stage == cases[i].stage && r.failure && r.bits != 255);
        if (cases[i].fault == NO_SELECTION || cases[i].fault == NO_ENTER ||
            cases[i].fault == BAD_FULL_GEOMETRY)
            assert(r.restored && !full);
        if (cases[i].fault == NO_EXIT) assert(!r.restored && full);
        if (cases[i].fault == NO_RESTORE_GEOMETRY ||
            cases[i].fault == PEER_CHANGED ||
            cases[i].fault == INVALID_ACCEPTED)
            assert(!r.restored);
    }
    const xcb_key_press_event_t invalid[] = {
        {.response_type = XCB_KEY_PRESS | 128, .event = SELF,
         .root = ROOT, .same_screen = 1},
        {.response_type = XCB_KEY_PRESS, .event = OTHER,
         .root = ROOT, .same_screen = 1},
        {.response_type = XCB_KEY_PRESS, .event = SELF,
         .root = OTHER, .same_screen = 1},
        {.response_type = XCB_KEY_PRESS, .event = SELF, .root = ROOT},
        {.response_type = XCB_KEY_PRESS, .event = SELF, .root = ROOT,
         .same_screen = 1, .state = 1}
    };
    for (unsigned i = 0; i < sizeof invalid / sizeof *invalid; ++i) {
        fullscreen_observe(NULL, ROOT, SELF, invalid + i, &r);
        assert(r.complete && r.stage == 1 && r.failure == FULLSCREEN_KEY);
    }
    puts("PASS fullscreen sequence and 32 negative controls");
    return 0;
}
