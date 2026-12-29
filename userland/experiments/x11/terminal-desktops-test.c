/* SPDX-License-Identifier: BSD-2-Clause */
/* Scripted manager dispatch tests the exact probe without a server or guest. */
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <xcb/xcb.h>

enum { ROOT = 10, SELF, OTHER, COUNT = 101, CURRENT, DESK };
enum fault {
    GOOD, BAD_BASELINE, GROW_IGNORED, SELECT_IGNORED, CURRENT_SHRINK,
    MOVE_IGNORED, OCCUPIED_SHRINK, EMPTY_IGNORED, BAD_ARRAY, SEND_ERROR,
    FLUSH_ERROR, CONNECTION_ERROR, POLL_ERROR, BAD_LIST, MISSING_ATOM
};
static enum fault fault;
static uint32_t count, current, own, other, initial_count;
static xcb_client_message_event_t queue[16];
static unsigned sent, dispatched, shrinks, polls;

static xcb_atom_t ewmh_atom(xcb_connection_t *c, const char *name)
{
    (void)c;
    if (!strcmp(name, "_NET_NUMBER_OF_DESKTOPS"))
        return COUNT;
    if (!strcmp(name, "_NET_CURRENT_DESKTOP"))
        return CURRENT;
    assert(!strcmp(name, "_NET_WM_DESKTOP"));
    return fault == MISSING_ATOM ? 0 : DESK;
}

static unsigned ewmh_snapshot(xcb_connection_t *c, xcb_window_t root,
                               xcb_window_t self)
{
    (void)c;
    assert(root == ROOT && self == SELF);
    return fault == BAD_BASELINE ? 31 : 63;
}

static unsigned ewmh_values(xcb_connection_t *c, xcb_window_t w,
                             const char *name, xcb_atom_t type,
                             uint32_t *values, unsigned capacity)
{
    (void)c;
    assert(capacity);
    if (!strcmp(name, "_NET_CLIENT_LIST")) {
        assert(w == ROOT && type == XCB_ATOM_WINDOW && capacity == 2);
        values[0] = OTHER;
        values[1] = fault == BAD_LIST ? OTHER : SELF;
        return 2;
    }
    assert(type == XCB_ATOM_CARDINAL);
    if (!strcmp(name, "_NET_NUMBER_OF_DESKTOPS"))
        values[0] = count;
    else if (!strcmp(name, "_NET_CURRENT_DESKTOP"))
        values[0] = current;
    else if (!strcmp(name, "_NET_WM_DESKTOP")) {
        assert(w == SELF || w == OTHER);
        values[0] = w == SELF ? own : other;
    } else {
        unsigned n;
        if (!strcmp(name, "_NET_DESKTOP_VIEWPORT"))
            n = count * 2;
        else {
            assert(!strcmp(name, "_NET_WORKAREA"));
            n = count * 4;
        }
        assert(n <= capacity);
        memset(values, 0, n * 4);
        return fault == BAD_ARRAY && sent ? n - 1 : n;
    }
    return 1;
}

#include "terminal-desktops.h"

xcb_void_cookie_t xcb_send_event_checked(xcb_connection_t *c, uint8_t propagate,
    xcb_window_t root, uint32_t mask, const char *bytes)
{
    (void)c;
    assert(!propagate && root == ROOT &&
           mask == (XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT |
                    XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY));
    assert(sent < 16);
    const xcb_client_message_event_t *m = (const void *)bytes;
    assert(m->response_type == XCB_CLIENT_MESSAGE && m->format == 32);
    assert(!m->data.data32[2] && !m->data.data32[3] && !m->data.data32[4]);
    assert(m->data.data32[1] == (m->type == DESK ? 2u : 0u));
    queue[sent++] = *m;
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
    return fault == SEND_ERROR ? calloc(1, sizeof(xcb_generic_error_t)) : NULL;
}

int poll(struct pollfd *fds, nfds_t nfds, int timeout)
{
    assert(!fds && !nfds && timeout == 10);
    ++polls;
    if (fault == POLL_ERROR)
        return -1;
    /* One event per sample makes server roundtrips insufficient as a barrier.
     * The probe must observe the later restoration publication as well. */
    if (dispatched < sent) {
        xcb_client_message_event_t m = queue[dispatched++];
        unsigned value = m.data.data32[0];
        switch (m.type) {
        case COUNT:
            assert(m.window == ROOT && value > 0 && value <= 16);
            if (value > count) {
                if (fault != GROW_IGNORED)
                    count = value;
            } else if (value < count) {
                ++shrinks;
                if ((current < value && own < value && other < value &&
                     fault != EMPTY_IGNORED) ||
                    (current >= value && fault == CURRENT_SHRINK) ||
                    (other >= value && fault == OCCUPIED_SHRINK))
                    count = value;
            }
            break;
        case CURRENT:
            assert(m.window == ROOT);
            if (value < count && !(value == initial_count && fault == SELECT_IGNORED))
                current = value;
            break;
        case DESK:
            assert(m.window == OTHER);
            /* Only listed indices are ever offered, including recovery. */
            if (value < count && !(value == initial_count && fault == MOVE_IGNORED))
                other = value;
            break;
        default:
            abort();
        }
    }
    return 0;
}

static struct desktops_result run_at(enum fault selected, uint32_t desks,
                                      uint32_t active)
{
    fault = selected;
    initial_count = count = desks;
    current = own = other = active;
    sent = dispatched = shrinks = polls = 0;
    memset(queue, 0, sizeof queue);
    struct desktops_result r;
    xcb_key_press_event_t key = {.response_type = XCB_KEY_PRESS,
        .event = SELF, .root = ROOT, .same_screen = 1};
    desktops_observe(NULL, ROOT, SELF, &key, &r);
    assert(r.complete && sent <= 12 && polls <= 128);
    assert((desktops_bits(&r) & 255) == r.bits);
    assert(desktops_color(&r, 0, 0) <= 0x101010);
    return r;
}

static struct desktops_result run(enum fault selected)
{
    return run_at(selected, 2, 0);
}

int main(void)
{
    struct desktops_result r = run(GOOD);
    assert(r.bits == 255 && !r.stage && !r.failure && r.restored);
    assert(sent == 8 && dispatched == 8 && shrinks == 3);
    assert(count == 2 && !current && !own && !other);
    assert(desktops_color(&r, 0, 4) == 0x040404 &&
           desktops_color(&r, 1, 5) == 0x080808);
    const xcb_atom_t kinds[] = {COUNT, CURRENT, COUNT, CURRENT,
                                  DESK, COUNT, DESK, COUNT};
    const uint32_t values[] = {3, 2, 2, 0, 2, 2, 0, 2};
    for (unsigned i = 0; i < 8; ++i)
        assert(queue[i].type == kinds[i] && queue[i].data.data32[0] == values[i]);
    r = run_at(GOOD, 1, 0);
    assert(r.bits == 255 && r.restored && count == 1);
    r = run_at(GOOD, 15, 14);
    assert(r.bits == 255 && r.restored && count == 15 && current == 14);
    for (unsigned i = 0; i < 3; ++i) {
        const uint32_t counts[] = {0, 16, 2};
        const uint32_t active[] = {0, 0, 2};
        r = run_at(GOOD, counts[i], active[i]);
        assert(r.failure == DESKTOPS_PRECONDITION && r.stage == 1 && !sent);
    }
    const struct { enum fault fault; unsigned stage; } cases[] = {
        {BAD_BASELINE, 1}, {GROW_IGNORED, 2}, {SELECT_IGNORED, 3},
        {CURRENT_SHRINK, 4}, {MOVE_IGNORED, 5}, {OCCUPIED_SHRINK, 6},
        {EMPTY_IGNORED, 7}, {BAD_ARRAY, 2}, {SEND_ERROR, 2},
        {FLUSH_ERROR, 2}, {CONNECTION_ERROR, 2}, {POLL_ERROR, 2},
        {BAD_LIST, 1}, {MISSING_ATOM, 1}
    };
    for (unsigned i = 0; i < sizeof cases / sizeof *cases; ++i) {
        r = run(cases[i].fault);
        assert(r.stage == cases[i].stage && r.failure && r.bits != 255);
        if (cases[i].fault == CURRENT_SHRINK ||
            cases[i].fault == OCCUPIED_SHRINK)
            assert(r.restored && count == 2 && !current && !other);
    }
    xcb_key_press_event_t key = {.response_type = XCB_KEY_PRESS | 128,
        .event = SELF, .root = ROOT, .same_screen = 1};
    desktops_observe(NULL, ROOT, SELF, &key, &r);
    assert(r.complete && r.stage == 1 && r.failure == DESKTOPS_KEY);
    puts("PASS three desktop ranges, FIFO barriers and 18 negative controls");
    return 0;
}
