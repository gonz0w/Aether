/* SPDX-License-Identifier: BSD-2-Clause */
/* Manager work advances only after polling, independently of server replies. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>

enum { ROOT = 10, SELF, OTHER, ACTIVE = 101, WM_STATE, CHANGE_STATE,
       PROTOCOLS, TAKE_FOCUS, DELETE_WINDOW };
enum fault {
    GOOD, BAD_BASELINE, BAD_LIST, BAD_DESK, MISSING_ATOM,
    INITIAL_ICONIC, MALFORMED_STATE, NULL_PROPERTY, OVERSIZE_PROPERTY,
    TRAILING_PROPERTY, WRONG_FORMAT, BAD_STATE, BAD_PEER_STATE,
    NO_PEER_FOCUS, NO_RETURN_FOCUS, NO_TAKE_FOCUS, STALE_TAKE_FOCUS,
    ZERO_TAKE_FOCUS, WRONG_PROTOCOL, WRONG_OFFER_WINDOW, BAD_OFFER_FORMAT,
    NO_ICONIFY, NO_UNMAP, NO_REMAP, NO_FINAL_FOCUS, SEND_ERROR,
    FLUSH_ERROR, CONNECTION_ERROR, POLL_ERROR, ATTR_ERROR, FOCUS_ERROR,
    UNVIEWABLE_ONLY, PREQUEUED_ONLY, FINAL_SNAPSHOT
};
static enum fault fault;
static uint32_t active, state, mapped;
static unsigned sent, dispatched, polls, checks, changes, maps, snapshots;
static xcb_client_message_event_t requests[16];
static xcb_generic_event_t *events[128];
static unsigned event_count, event_cursor;
static xcb_timestamp_t key_time = 12345;

static xcb_atom_t ewmh_atom(xcb_connection_t *c, const char *name)
{
    (void)c;
    if (fault == MISSING_ATOM) return 0;
    if (!strcmp(name, "_NET_ACTIVE_WINDOW")) return ACTIVE;
    if (!strcmp(name, "WM_STATE")) return WM_STATE;
    if (!strcmp(name, "WM_CHANGE_STATE")) return CHANGE_STATE;
    if (!strcmp(name, "WM_PROTOCOLS")) return PROTOCOLS;
    if (!strcmp(name, "WM_TAKE_FOCUS")) return TAKE_FOCUS;
    assert(!strcmp(name, "WM_DELETE_WINDOW"));
    return DELETE_WINDOW;
}

static unsigned ewmh_snapshot(xcb_connection_t *c, xcb_window_t root,
                               xcb_window_t self)
{
    (void)c;
    assert(root == ROOT && self == SELF);
    ++snapshots;
    return fault == BAD_BASELINE ||
        (fault == FINAL_SNAPSHOT && snapshots > 1) ? 31 : 63;
}

static unsigned ewmh_values(xcb_connection_t *c, xcb_window_t window,
    const char *name, xcb_atom_t type, uint32_t *values, unsigned capacity)
{
    (void)c;
    assert(capacity);
    if (!strcmp(name, "_NET_CLIENT_LIST")) {
        assert(window == ROOT && type == XCB_ATOM_WINDOW && capacity == 2);
        values[0] = SELF;
        values[1] = fault == BAD_LIST ? SELF : OTHER;
        return 2;
    }
    if (!strcmp(name, "_NET_ACTIVE_WINDOW")) {
        assert(window == ROOT && type == XCB_ATOM_WINDOW);
        values[0] = active;
        return 1;
    }
    if (!strcmp(name, "WM_STATE")) {
        assert((window == SELF || window == OTHER) && type == WM_STATE &&
               capacity == 2);
        values[0] = window == SELF ? state :
            fault == BAD_PEER_STATE ? 3 : 1;
        values[1] = XCB_NONE;
        if (fault == BAD_STATE) values[0] = 2;
        if (fault == MALFORMED_STATE || fault == NULL_PROPERTY ||
            fault == TRAILING_PROPERTY || fault == WRONG_FORMAT) return 0;
        return fault == OVERSIZE_PROPERTY ? 17 : 2;
    }
    assert(type == XCB_ATOM_CARDINAL);
    if (!strcmp(name, "_NET_NUMBER_OF_DESKTOPS")) values[0] = 1;
    else if (!strcmp(name, "_NET_CURRENT_DESKTOP")) values[0] = 0;
    else {
        assert(!strcmp(name, "_NET_WM_DESKTOP"));
        assert(window == SELF || window == OTHER);
        values[0] = fault == BAD_DESK && window == OTHER ? 1 : 0;
    }
    return 1;
}

static int ewmh_text(xcb_connection_t *c, xcb_window_t window,
    const char *name, xcb_atom_t type, const char *expected)
{
    (void)c;
    assert(!strcmp(name, "WM_NAME") && type == XCB_ATOM_STRING);
    assert(window == SELF || window == OTHER);
    return !strcmp(expected, window == SELF ? "Aether Terminal" :
                                             "Aether Terminal 2");
}

xcb_get_window_attributes_cookie_t xcb_get_window_attributes(
    xcb_connection_t *c, xcb_window_t window)
{
    (void)c;
    assert(window == SELF || window == OTHER);
    return (xcb_get_window_attributes_cookie_t){window};
}

xcb_get_window_attributes_reply_t *xcb_get_window_attributes_reply(
    xcb_connection_t *c, xcb_get_window_attributes_cookie_t cookie,
    xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    if (fault == ATTR_ERROR) return NULL;
    xcb_get_window_attributes_reply_t *r = calloc(1, sizeof *r);
    assert(r);
    r->map_state = cookie.sequence == SELF && !mapped ?
        fault == UNVIEWABLE_ONLY ? XCB_MAP_STATE_UNVIEWABLE :
        XCB_MAP_STATE_UNMAPPED : XCB_MAP_STATE_VIEWABLE;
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
    if (fault == FOCUS_ERROR) return NULL;
    xcb_get_input_focus_reply_t *r = calloc(1, sizeof *r);
    assert(r);
    r->focus = active;
    return r;
}

xcb_void_cookie_t xcb_change_property_checked(xcb_connection_t *c, uint8_t mode,
    xcb_window_t window, xcb_atom_t property, xcb_atom_t type, uint8_t format,
    uint32_t length, const void *data)
{
    (void)c;
    assert(mode == XCB_PROP_MODE_REPLACE && window == SELF &&
           property == XCB_ATOM_WM_NAME && type == XCB_ATOM_STRING &&
           format == 8 && length == strlen("Aether Terminal") &&
           !memcmp(data, "Aether Terminal", length));
    ++changes;
    return (xcb_void_cookie_t){1};
}

xcb_void_cookie_t xcb_send_event_checked(xcb_connection_t *c, uint8_t propagate,
    xcb_window_t root, uint32_t mask, const char *bytes)
{
    (void)c;
    const xcb_client_message_event_t *m = (const void *)bytes;
    assert(!propagate && root == ROOT && mask ==
        (XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT |
         XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY));
    assert(m->response_type == XCB_CLIENT_MESSAGE && m->format == 32);
    assert(m->window == SELF || m->window == OTHER);
    assert(sent < 16);
    if (m->type == ACTIVE) {
        assert(m->data.data32[0] == 2 &&
               m->data.data32[1] == key_time &&
               !m->data.data32[3] && !m->data.data32[4]);
    } else {
        assert(m->type == CHANGE_STATE && m->window == SELF &&
               m->data.data32[0] == 3 && !m->data.data32[1] &&
               !m->data.data32[2] && !m->data.data32[3] &&
               !m->data.data32[4]);
    }
    requests[sent++] = *m;
    return (xcb_void_cookie_t){sent};
}

xcb_void_cookie_t xcb_map_window_checked(xcb_connection_t *c,
                                        xcb_window_t window)
{
    (void)c;
    assert(window == SELF && sent < 16);
    requests[sent++] = (xcb_client_message_event_t){.type = 0,
                                                   .window = window};
    ++maps;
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

xcb_generic_event_t *xcb_poll_for_event(xcb_connection_t *c)
{
    (void)c;
    return event_cursor < event_count ? events[event_cursor++] : NULL;
}

static void offer(void)
{
    if (fault == NO_TAKE_FOCUS) return;
    assert(event_count < 128);
    xcb_client_message_event_t *event = calloc(1, sizeof(xcb_generic_event_t));
    assert(event);
    event->response_type = XCB_CLIENT_MESSAGE | 128;
    event->format = fault == BAD_OFFER_FORMAT ? 8 : 32;
    event->type = PROTOCOLS;
    event->window = fault == WRONG_OFFER_WINDOW ? OTHER : SELF;
    event->data.data32[0] = fault == WRONG_PROTOCOL ?
        DELETE_WINDOW : TAKE_FOCUS;
    event->data.data32[1] = fault == ZERO_TAKE_FOCUS ? 0 :
        fault == STALE_TAKE_FOCUS ? key_time - 1 : key_time;
    events[event_count++] = (void *)event;
}

#include "terminal-lifecycle.h"

int poll(struct pollfd *fds, nfds_t nfds, int timeout)
{
    assert(!fds && !nfds && timeout == 10);
    ++polls;
    if (fault == POLL_ERROR) return -1;
    if (dispatched < sent) {
        xcb_client_message_event_t request = requests[dispatched++];
        if (request.type == ACTIVE) {
            if (request.window == OTHER) {
                if (fault != NO_PEER_FOCUS) active = OTHER;
            } else {
                if (fault != PREQUEUED_ONLY) offer();
                if (fault != NO_RETURN_FOCUS &&
                    !(fault == NO_FINAL_FOCUS && maps)) active = SELF;
            }
        } else if (request.type == CHANGE_STATE) {
            if (fault != NO_ICONIFY) state = 3;
            if (fault != NO_UNMAP) mapped = 0;
            active = OTHER;
        } else if (fault != NO_REMAP) {
            state = mapped = 1;
        }
    }
    return 0;
}

static void event_controls(void)
{
    struct lifecycle_probe probe = {.root = ROOT, .self = SELF,
        .protocols = PROTOCOLS, .take_focus = TAKE_FOCUS};
    struct lifecycle_result result = {0};
    unsigned offered = 0;
    fault = GOOD;
    event_count = 65;
    event_cursor = 0;
    for (unsigned i = 0; i < event_count; ++i) {
        events[i] = calloc(1, sizeof *events[i]);
        assert(events[i]);
        events[i]->response_type = XCB_EXPOSE;
        events[i]->sequence = i;
    }
    assert(lifecycle_events(&probe, &result, 0, &offered) ==
           LIFECYCLE_EVENTS);
    assert(!offered && event_cursor == 64 &&
           result.deferred_count == 64);
    for (unsigned i = 0; i < 65; ++i) {
        xcb_generic_event_t *event = lifecycle_event(NULL, &result);
        assert(event == events[i] && event->sequence == i);
        free(event);
    }
    assert(!lifecycle_event(NULL, &result));
    lifecycle_cleanup(&result);
    assert(!result.deferred_count && !result.deferred_next);
    const struct {
        uint32_t requested, received;
        unsigned expected;
    } times[] = {
        {12345, 12345, LIFECYCLE_OK},
        {12345, 12346, LIFECYCLE_OK},
        {UINT32_MAX - 8, 7, LIFECYCLE_OK},
        {7, UINT32_MAX - 8, LIFECYCLE_MISMATCH},
        {12345, 12344, LIFECYCLE_MISMATCH},
        {12345, 0, LIFECYCLE_MISMATCH}
    };
    for (unsigned i = 0; i < sizeof times / sizeof *times; ++i) {
        probe.time = times[i].requested;
        event_count = event_cursor = offered = 0;
        offer();
        ((xcb_client_message_event_t *)events[0])->data.data32[1] =
            times[i].received;
        assert(lifecycle_events(&probe, &result, 1, &offered) ==
               times[i].expected);
        assert(offered == (times[i].expected == LIFECYCLE_OK));
        xcb_generic_event_t *event = lifecycle_event(NULL, &result);
        assert(event == events[0]);
        free(event);
        lifecycle_cleanup(&result);
    }
    event_count = 1;
    event_cursor = offered = 0;
    events[0] = calloc(1, sizeof *events[0]);
    assert(events[0]);
    assert(lifecycle_events(&probe, &result, 1, &offered) ==
           LIFECYCLE_TRANSPORT);
    assert(result.deferred_count == 1 && !offered);
    lifecycle_cleanup(&result);
}

static struct lifecycle_result run(enum fault selected_fault)
{
    fault = selected_fault;
    active = SELF;
    state = fault == INITIAL_ICONIC ? 3 : 1;
    mapped = 1;
    sent = dispatched = polls = checks = changes = maps = snapshots = 0;
    event_count = event_cursor = 0;
    memset(requests, 0, sizeof requests);
    memset(events, 0, sizeof events);
    if (fault == PREQUEUED_ONLY) offer();
    struct lifecycle_result result;
    xcb_key_press_event_t key = {.response_type = XCB_KEY_PRESS, .detail = 74,
        .event = SELF, .root = ROOT, .same_screen = 1, .time = key_time};
    lifecycle_observe(NULL, ROOT, SELF, &key, &result);
    assert(result.complete && sent <= 10 && polls <= 512);
    assert((lifecycle_bits(&result) & 255) == result.bits);
    lifecycle_cleanup(&result);
    for (unsigned i = event_cursor; i < event_count; ++i) free(events[i]);
    return result;
}

int main(void)
{
    struct lifecycle_result result = run(GOOD);
    assert(result.bits == 255 && !result.stage && !result.failure &&
           result.restored);
    assert(state == 1 && mapped && active == SELF);
    assert(sent == 5 && dispatched == sent && maps == 1 && changes == 1);
    assert(requests[0].type == ACTIVE && requests[0].window == OTHER);
    assert(requests[1].type == ACTIVE && requests[1].window == SELF);
    assert(requests[2].type == CHANGE_STATE);
    assert(!requests[3].type);
    assert(requests[4].type == ACTIVE && requests[4].window == SELF);
    assert(lifecycle_color(&result, 0, 0) == 0x010101 &&
           lifecycle_color(&result, 1, 5) == 0x010101);
    const struct { enum fault fault; unsigned stage; } cases[] = {
        {BAD_BASELINE, 1}, {BAD_LIST, 1}, {BAD_DESK, 1}, {MISSING_ATOM, 1},
        {INITIAL_ICONIC, 1}, {MALFORMED_STATE, 1}, {NULL_PROPERTY, 1},
        {OVERSIZE_PROPERTY, 1}, {TRAILING_PROPERTY, 1}, {WRONG_FORMAT, 1},
        {BAD_STATE, 1}, {BAD_PEER_STATE, 1}, {ATTR_ERROR, 1},
        {FOCUS_ERROR, 1}, {NO_PEER_FOCUS, 2}, {NO_RETURN_FOCUS, 3},
        {NO_TAKE_FOCUS, 3}, {STALE_TAKE_FOCUS, 3}, {ZERO_TAKE_FOCUS, 3},
        {WRONG_PROTOCOL, 3}, {WRONG_OFFER_WINDOW, 3}, {BAD_OFFER_FORMAT, 3},
        {NO_ICONIFY, 4}, {NO_UNMAP, 5}, {NO_REMAP, 6}, {NO_FINAL_FOCUS, 7},
        {SEND_ERROR, 2}, {FLUSH_ERROR, 2}, {CONNECTION_ERROR, 1},
        {POLL_ERROR, 2}, {UNVIEWABLE_ONLY, 5}, {PREQUEUED_ONLY, 3},
        {FINAL_SNAPSHOT, 8}
    };
    for (unsigned i = 0; i < sizeof cases / sizeof *cases; ++i) {
        result = run(cases[i].fault);
        if (result.stage != cases[i].stage)
            fprintf(stderr, "fault %u stage %u expected %u\n",
                    cases[i].fault, result.stage, cases[i].stage);
        assert(result.stage == cases[i].stage && result.failure &&
               result.bits != 255);
    }
    const xcb_key_press_event_t invalid[] = {
        {.response_type = XCB_KEY_PRESS | 128, .detail = 74, .event = SELF,
         .root = ROOT, .same_screen = 1, .time = key_time},
        {.response_type = XCB_KEY_PRESS, .detail = 74, .event = OTHER,
         .root = ROOT, .same_screen = 1, .time = key_time},
        {.response_type = XCB_KEY_PRESS, .detail = 74, .event = SELF,
         .root = OTHER, .same_screen = 1, .time = key_time},
        {.response_type = XCB_KEY_PRESS, .detail = 74, .event = SELF,
         .root = ROOT,
         .time = key_time},
        {.response_type = XCB_KEY_PRESS, .detail = 74, .event = SELF,
         .root = ROOT,
         .same_screen = 1, .state = 1, .time = key_time},
        {.response_type = XCB_KEY_PRESS, .detail = 74, .event = SELF,
         .root = ROOT,
         .same_screen = 1},
        {.response_type = XCB_KEY_PRESS, .detail = 73, .event = SELF,
         .root = ROOT, .same_screen = 1, .time = key_time}
    };
    for (unsigned i = 0; i < sizeof invalid / sizeof *invalid; ++i) {
        lifecycle_observe(NULL, ROOT, SELF, invalid + i, &result);
        assert(result.complete && result.stage == 1 && result.failure);
        lifecycle_cleanup(&result);
    }
    event_controls();
    puts("PASS lifecycle sequence, 40 negative and 8 event controls");
    return 0;
}
