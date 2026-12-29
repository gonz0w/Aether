/* SPDX-License-Identifier: BSD-2-Clause */
/* The scripted manager advances separately from the client's checked writes. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>

enum { ROOT = 10, SELF, OTHER, STATE = 101, STICKY, STRUT, PARTIAL };
enum fault {
    GOOD, BAD_BASELINE, BAD_LIST, BAD_AREA, BAD_DESK, MISSING_ATOM,
    INITIAL_STICKY, INITIAL_STRUT, MALFORMED_STATE, MALFORMED_STRUT,
    NO_STICKY, NO_LEGACY, NO_PARTIAL, NO_PARTIAL_CHANGE, NO_FALLBACK,
    NO_RELEASE, NO_UNSTICK, SEND_ERROR, FLUSH_ERROR, CONNECTION_ERROR,
    POLL_ERROR, GEOMETRY_ERROR
};
static enum fault fault;
static unsigned sticky, legacy_present, partial_present, top;
static uint32_t legacy[4], partial[12];
static unsigned sent, dispatched, polls, changes, deletes, checks;
struct request { unsigned kind; xcb_atom_t property; uint32_t action; };
static struct request queue[32];
static struct { xcb_window_t window; xcb_atom_t property, type; } reading;

static xcb_atom_t ewmh_atom(xcb_connection_t *c, const char *name)
{
    (void)c;
    if (!strcmp(name, "_NET_WM_STATE")) return STATE;
    if (!strcmp(name, "_NET_WM_STATE_STICKY")) return STICKY;
    if (!strcmp(name, "_NET_WM_STRUT")) return STRUT;
    assert(!strcmp(name, "_NET_WM_STRUT_PARTIAL"));
    return fault == MISSING_ATOM ? 0 : PARTIAL;
}

static unsigned ewmh_snapshot(xcb_connection_t *c, xcb_window_t root,
                               xcb_window_t self)
{
    (void)c;
    assert(root == ROOT && self == SELF);
    return fault == BAD_BASELINE ? 31 : 63;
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
    assert(type == XCB_ATOM_CARDINAL);
    if (!strcmp(name, "_NET_NUMBER_OF_DESKTOPS")) values[0] = 1;
    else if (!strcmp(name, "_NET_CURRENT_DESKTOP")) values[0] = 0;
    else if (!strcmp(name, "_NET_WM_DESKTOP")) {
        assert(window == SELF || window == OTHER);
        values[0] = window == SELF && sticky ? UINT32_MAX : 0;
        if (fault == BAD_DESK && window == OTHER) values[0] = 1;
    } else if (!strcmp(name, "_NET_DESKTOP_VIEWPORT")) {
        assert(window == ROOT && capacity >= 2);
        values[0] = values[1] = 0;
        return 2;
    } else {
        assert(!strcmp(name, "_NET_WORKAREA") && window == ROOT && capacity >= 4);
        values[0] = 0;
        values[1] = top;
        values[2] = 640;
        values[3] = 480 - top;
        return fault == BAD_AREA ? 3 : 4;
    }
    return 1;
}

xcb_get_property_cookie_t xcb_get_property(xcb_connection_t *c, uint8_t remove,
    xcb_window_t window, xcb_atom_t property, xcb_atom_t type,
    uint32_t offset, uint32_t length)
{
    (void)c;
    assert(!remove && !offset && length <= 32);
    assert(window == SELF || window == OTHER);
    assert(property == STATE || property == STRUT || property == PARTIAL);
    reading.window = window;
    reading.property = property;
    reading.type = type;
    return (xcb_get_property_cookie_t){1};
}

xcb_get_property_reply_t *xcb_get_property_reply(xcb_connection_t *c,
    xcb_get_property_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)cookie;
    (void)error;
    uint32_t data[12] = {0};
    unsigned n = 0, present = 0;
    xcb_atom_t type = XCB_ATOM_CARDINAL;
    if (reading.property == STATE) {
        type = XCB_ATOM_ATOM;
        present = 1;
        if (reading.window == SELF && sticky) data[n++] = STICKY;
    } else if (reading.window == SELF && reading.property == STRUT) {
        present = legacy_present;
        if (present) { n = 4; memcpy(data, legacy, sizeof legacy); }
    } else if (reading.window == SELF && reading.property == PARTIAL) {
        present = partial_present;
        if (present) { n = 12; memcpy(data, partial, sizeof partial); }
    }
    xcb_get_property_reply_t *r = calloc(1, sizeof *r + n * 4);
    assert(r);
    r->response_type = 1;
    r->type = present ? type : XCB_NONE;
    r->format = present ? 32 : 0;
    r->length = r->value_len = n;
    memcpy(r + 1, data, n * 4);
    if ((fault == MALFORMED_STATE && reading.property == STATE) ||
        (fault == MALFORMED_STRUT && reading.property == STRUT)) {
        r->type = XCB_ATOM_STRING;
        r->format = 8;
    }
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
    assert(w == ROOT);
    return (xcb_get_geometry_cookie_t){1};
}

xcb_get_geometry_reply_t *xcb_get_geometry_reply(xcb_connection_t *c,
    xcb_get_geometry_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)cookie;
    (void)error;
    if (fault == GEOMETRY_ERROR) return NULL;
    xcb_get_geometry_reply_t *r = calloc(1, sizeof *r);
    assert(r);
    r->root = ROOT;
    r->width = 640;
    r->height = 480;
    return r;
}

static xcb_void_cookie_t enqueue(unsigned kind, xcb_atom_t property,
                                  uint32_t action)
{
    assert(sent < 32);
    queue[sent++] = (struct request){kind, property, action};
    return (xcb_void_cookie_t){sent};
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
           m->window == SELF && m->type == STATE);
    assert(m->data.data32[0] <= 1 && m->data.data32[1] == STICKY &&
           !m->data.data32[2] && m->data.data32[3] == 2 && !m->data.data32[4]);
    return enqueue(STATE, STATE, m->data.data32[0]);
}

xcb_void_cookie_t xcb_change_property_checked(xcb_connection_t *c, uint8_t mode,
    xcb_window_t window, xcb_atom_t property, xcb_atom_t type, uint8_t format,
    uint32_t length, const void *data)
{
    (void)c;
    assert(mode == XCB_PROP_MODE_REPLACE && window == SELF &&
           type == XCB_ATOM_CARDINAL && format == 32);
    ++changes;
    if (property == STRUT) {
        assert(length == 4);
        memcpy(legacy, data, sizeof legacy);
        legacy_present = 1;
        assert(!legacy[0] && !legacy[1] && !legacy[3]);
        assert(legacy[2] == 12 || legacy[2] == 16);
    } else {
        assert(property == PARTIAL && length == 12);
        memcpy(partial, data, sizeof partial);
        partial_present = 1;
        assert(!partial[0] && !partial[1] && !partial[3]);
        assert(partial[2] == 24 || partial[2] == 20);
        assert(partial[8] == 160 && partial[9] == 319);
    }
    return enqueue(STRUT, property, property == STRUT ? legacy[2] : partial[2]);
}

xcb_void_cookie_t xcb_delete_property_checked(xcb_connection_t *c,
    xcb_window_t window, xcb_atom_t property)
{
    (void)c;
    assert(window == SELF && (property == STRUT || property == PARTIAL));
    ++deletes;
    if (property == STRUT) legacy_present = 0;
    else partial_present = 0;
    return enqueue(STRUT, property, 0);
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

#include "terminal-workareas.h"

int poll(struct pollfd *fds, nfds_t nfds, int timeout)
{
    assert(!fds && !nfds && timeout == 10);
    ++polls;
    if (fault == POLL_ERROR) return -1;
    if (dispatched < sent) {
        struct request r = queue[dispatched++];
        if (r.kind == STATE) {
            if ((r.action && fault != NO_STICKY) ||
                (!r.action && fault != NO_UNSTICK))
                sticky = r.action;
        } else if (sticky) {
            if (partial_present) {
                if (fault != NO_PARTIAL &&
                    !(fault == NO_PARTIAL_CHANGE && partial[2] == 20))
                    top = partial[2];
            } else if (legacy_present) {
                if (fault != NO_LEGACY &&
                    !(fault == NO_FALLBACK && legacy[2] == 16))
                    top = legacy[2];
            } else if (fault != NO_RELEASE) top = 0;
        }
        if (!sticky) top = 0;
    }
    return 0;
}

static struct workareas_result run(enum fault selected)
{
    fault = selected;
    sticky = fault == INITIAL_STICKY;
    legacy_present = fault == INITIAL_STRUT;
    partial_present = top = 0;
    sent = dispatched = polls = changes = deletes = checks = 0;
    memset(legacy, 0, sizeof legacy);
    memset(partial, 0, sizeof partial);
    memset(queue, 0, sizeof queue);
    struct workareas_result r;
    xcb_key_press_event_t key = {.response_type = XCB_KEY_PRESS,
        .event = SELF, .root = ROOT, .same_screen = 1};
    workareas_observe(NULL, ROOT, SELF, &key, &r);
    assert(r.complete && sent <= 16 && polls <= 256);
    assert((workareas_bits(&r) & 255) == r.bits);
    return r;
}

int main(void)
{
    struct workareas_result r = run(GOOD);
    assert(r.bits == 255 && !r.stage && !r.failure && r.restored);
    assert(!sticky && !legacy_present && !partial_present && !top);
    assert(changes == 4 && deletes == 2 && sent == 8 && dispatched == sent);
    const xcb_atom_t properties[] = {STATE, STRUT, PARTIAL, STRUT,
                                    PARTIAL, PARTIAL, STRUT, STATE};
    const uint32_t values[] = {1, 12, 24, 16, 20, 0, 0, 0};
    for (unsigned i = 0; i < 8; ++i)
        assert(queue[i].property == properties[i] && queue[i].action == values[i]);
    assert(workareas_color(&r, 0, 0) == 0x010101 &&
           workareas_color(&r, 1, 5) == 0);
    const struct { enum fault fault; unsigned stage; } cases[] = {
        {BAD_BASELINE, 1}, {BAD_LIST, 1}, {BAD_AREA, 1}, {BAD_DESK, 1},
        {MISSING_ATOM, 1}, {INITIAL_STICKY, 1}, {INITIAL_STRUT, 1},
        {MALFORMED_STATE, 1}, {MALFORMED_STRUT, 1}, {GEOMETRY_ERROR, 1},
        {NO_STICKY, 2}, {NO_LEGACY, 3}, {NO_PARTIAL, 4},
        {NO_PARTIAL_CHANGE, 5}, {NO_FALLBACK, 6}, {NO_RELEASE, 7},
        {NO_UNSTICK, 8}, {SEND_ERROR, 2}, {FLUSH_ERROR, 2},
        {CONNECTION_ERROR, 2}, {POLL_ERROR, 2}
    };
    for (unsigned i = 0; i < sizeof cases / sizeof *cases; ++i) {
        r = run(cases[i].fault);
        assert(r.stage == cases[i].stage && r.failure && r.bits != 255);
        if (cases[i].fault >= NO_STICKY && cases[i].fault <= NO_RELEASE) {
            assert(r.restored && !sticky && !legacy_present &&
                   !partial_present && !top);
        }
        if (cases[i].fault == NO_UNSTICK) assert(!r.restored);
    }
    const xcb_key_press_event_t invalid[] = {
        {.response_type = XCB_KEY_PRESS | 128, .event = SELF, .root = ROOT, .same_screen = 1},
        {.response_type = XCB_KEY_PRESS, .event = OTHER, .root = ROOT, .same_screen = 1},
        {.response_type = XCB_KEY_PRESS, .event = SELF, .root = OTHER, .same_screen = 1},
        {.response_type = XCB_KEY_PRESS, .event = SELF, .root = ROOT},
        {.response_type = XCB_KEY_PRESS, .event = SELF, .root = ROOT, .same_screen = 1, .state = 1}
    };
    for (unsigned i = 0; i < sizeof invalid / sizeof *invalid; ++i) {
        workareas_observe(NULL, ROOT, SELF, invalid + i, &r);
        assert(r.complete && r.stage == 1 && r.failure == WORKAREAS_KEY);
    }
    puts("PASS workarea sequence and 26 negative controls");
    return 0;
}
