/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_TERMINAL_LIFECYCLE_H
#define AETHER_TERMINAL_LIFECYCLE_H
#include <poll.h>

/* The normal loop replays every deferred event. A full queue stops observation
 * before another event is consumed. */
enum lifecycle_failure {
    LIFECYCLE_OK, LIFECYCLE_KEY, LIFECYCLE_PRECONDITION, LIFECYCLE_SEND,
    LIFECYCLE_TRANSPORT, LIFECYCLE_TIMEOUT, LIFECYCLE_MISMATCH,
    LIFECYCLE_EVENTS
};
struct lifecycle_state {
    uint32_t count, current, self_state, peer_state, active, peer_present;
};
struct lifecycle_result {
    unsigned bits, stage, failure, restored, complete;
    struct lifecycle_state initial, final;
    xcb_generic_event_t *deferred[64];
    unsigned deferred_count, deferred_next;
};
struct lifecycle_probe {
    xcb_connection_t *connection;
    xcb_window_t root, self, other, clients[2];
    xcb_atom_t wm_state, change_state, protocols, take_focus, active;
    xcb_timestamp_t time;
};

static xcb_generic_event_t *lifecycle_event(xcb_connection_t *c,
                                            struct lifecycle_result *r)
{
    if (r->deferred_next < r->deferred_count) {
        xcb_generic_event_t *event = r->deferred[r->deferred_next];
        r->deferred[r->deferred_next++] = NULL;
        return event;
    }
    return xcb_poll_for_event(c);
}

static void lifecycle_cleanup(struct lifecycle_result *r)
{
    while (r->deferred_next < r->deferred_count)
        free(r->deferred[r->deferred_next++]);
    r->deferred_count = r->deferred_next = 0;
}

static unsigned lifecycle_events(struct lifecycle_probe *p,
                                  struct lifecycle_result *r,
                                  unsigned collect, unsigned *offered)
{
    while (r->deferred_count < 64) {
        xcb_generic_event_t *event = xcb_poll_for_event(p->connection);
        if (!event)
            return xcb_connection_has_error(p->connection) ?
                LIFECYCLE_TRANSPORT : LIFECYCLE_OK;
        r->deferred[r->deferred_count++] = event;
        if (!(event->response_type & 127))
            return LIFECYCLE_TRANSPORT;
        if (collect && (event->response_type & 127) == XCB_CLIENT_MESSAGE) {
            const xcb_client_message_event_t *message = (const void *)event;
            if (message->window == p->self && message->type == p->protocols &&
                message->data.data32[0] == p->take_focus) {
                /* The request time is advisory. The manager can advance its
                 * event time beyond the physical key before making an offer. */
                if (message->response_type != (XCB_CLIENT_MESSAGE | 128) ||
                    message->format != 32 || !message->data.data32[1] ||
                    (int32_t)(message->data.data32[1] - p->time) < 0)
                    return LIFECYCLE_MISMATCH;
                *offered = 1;
            }
        }
    }
    return LIFECYCLE_EVENTS;
}

static int lifecycle_state_value(struct lifecycle_probe *p,
                                  xcb_window_t window, uint32_t *value)
{
    uint32_t state[2];
    *value = 0;
    if (ewmh_values(p->connection, window, "WM_STATE", p->wm_state,
                    state, 2) != 2 || (state[0] != 1 && state[0] != 3))
        return 0;
    *value = state[0];
    return 1;
}

static int lifecycle_read(struct lifecycle_probe *p, struct lifecycle_state *s,
                           unsigned *viewable, xcb_window_t *focused)
{
    uint32_t clients[2], active, desktop;
    memset(s, 0, sizeof *s);
    *viewable = 0;
    *focused = XCB_NONE;
    if (ewmh_values(p->connection, p->root, "_NET_CLIENT_LIST",
                    XCB_ATOM_WINDOW, clients, 2) != 2 ||
        memcmp(clients, p->clients, sizeof clients) ||
        ewmh_values(p->connection, p->root, "_NET_NUMBER_OF_DESKTOPS",
                    XCB_ATOM_CARDINAL, &s->count, 1) != 1 || s->count != 1 ||
        ewmh_values(p->connection, p->root, "_NET_CURRENT_DESKTOP",
                    XCB_ATOM_CARDINAL, &s->current, 1) != 1 || s->current ||
        ewmh_values(p->connection, p->self, "_NET_WM_DESKTOP",
                    XCB_ATOM_CARDINAL, &desktop, 1) != 1 || desktop ||
        ewmh_values(p->connection, p->other, "_NET_WM_DESKTOP",
                    XCB_ATOM_CARDINAL, &desktop, 1) != 1 || desktop ||
        !lifecycle_state_value(p, p->self, &s->self_state) ||
        !lifecycle_state_value(p, p->other, &s->peer_state) ||
        s->peer_state != 1 ||
        ewmh_values(p->connection, p->root, "_NET_ACTIVE_WINDOW",
                    XCB_ATOM_WINDOW, &active, 1) != 1)
        return 0;
    xcb_get_window_attributes_reply_t *self = xcb_get_window_attributes_reply(
        p->connection, xcb_get_window_attributes(p->connection, p->self), NULL);
    xcb_get_window_attributes_reply_t *peer = xcb_get_window_attributes_reply(
        p->connection, xcb_get_window_attributes(p->connection, p->other),
        NULL);
    xcb_get_input_focus_reply_t *focus = xcb_get_input_focus_reply(
        p->connection,
        xcb_get_input_focus(p->connection), NULL);
    int valid = self && peer && focus &&
        peer->map_state == XCB_MAP_STATE_VIEWABLE;
    if (valid) {
        *viewable = self->map_state == XCB_MAP_STATE_VIEWABLE ? 1 :
            self->map_state == XCB_MAP_STATE_UNMAPPED ? 0 : 2;
        *focused = focus->focus == active ? active : XCB_NONE;
        s->active = *focused == p->self;
        s->peer_present = 1;
    }
    free(self);
    free(peer);
    free(focus);
    return valid;
}

static unsigned lifecycle_checked(struct lifecycle_probe *p,
                                    xcb_void_cookie_t cookie)
{
    if (xcb_flush(p->connection) <= 0 ||
        xcb_connection_has_error(p->connection))
        return LIFECYCLE_TRANSPORT;
    xcb_generic_error_t *error = xcb_request_check(p->connection, cookie);
    if (error) {
        free(error);
        return LIFECYCLE_SEND;
    }
    return xcb_connection_has_error(p->connection) ?
        LIFECYCLE_TRANSPORT : LIFECYCLE_OK;
}

static unsigned lifecycle_activate(struct lifecycle_probe *p,
                                     xcb_window_t target)
{
    xcb_client_message_event_t message = {
        .response_type = XCB_CLIENT_MESSAGE, .format = 32,
        .window = target, .type = p->active,
        .data.data32 = {2, p->time, 0, 0, 0}};
    return lifecycle_checked(p, xcb_send_event_checked(p->connection, 0,
        p->root, XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT |
        XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY, (const char *)&message));
}

static unsigned lifecycle_iconify(struct lifecycle_probe *p)
{
    xcb_client_message_event_t message = {
        .response_type = XCB_CLIENT_MESSAGE, .format = 32,
        .window = p->self, .type = p->change_state,
        .data.data32 = {3, 0, 0, 0, 0}};
    return lifecycle_checked(p, xcb_send_event_checked(p->connection, 0,
        p->root, XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT |
        XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY, (const char *)&message));
}

/* Two samples establish convergence. target zero leaves focus open during
 * iconification. viewable 2 postpones the independent map check. */
static unsigned lifecycle_wait(struct lifecycle_probe *p,
                                 struct lifecycle_result *r,
                                 struct lifecycle_state *seen,
                                 uint32_t state, unsigned viewable,
                                 xcb_window_t target, unsigned offer)
{
    unsigned consecutive = 0, offered = 0;
    for (unsigned i = 0; i < 48; ++i) {
        if (poll(NULL, 0, 10) || xcb_connection_has_error(p->connection))
            return LIFECYCLE_TRANSPORT;
        unsigned result = lifecycle_events(p, r, offer, &offered);
        if (result)
            return result;
        unsigned mapped;
        xcb_window_t focused;
        int valid = lifecycle_read(p, seen, &mapped, &focused) &&
            seen->self_state == state &&
            (viewable == 2 || mapped == viewable) &&
            (!target || focused == target) && (!offer || offered);
        consecutive = valid ? consecutive + 1 : 0;
        if (consecutive == 2)
            return LIFECYCLE_OK;
    }
    return LIFECYCLE_TIMEOUT;
}

static void lifecycle_observe(xcb_connection_t *c, xcb_window_t root,
                               xcb_window_t self,
                               const xcb_key_press_event_t *key,
                               struct lifecycle_result *r)
{
    struct lifecycle_probe p = {.connection = c, .root = root, .self = self,
                                .time = key->time};
    struct lifecycle_state seen;
    unsigned viewable, ignored = 0;
    xcb_window_t focused;
    memset(r, 0, sizeof *r);
    r->stage = 1;
    r->failure = LIFECYCLE_KEY;
    if (key->response_type != XCB_KEY_PRESS || key->event != self ||
        key->root != root || !key->same_screen || key->state || !key->time ||
        key->detail != 74)
        goto complete;
    r->failure = LIFECYCLE_PRECONDITION;
    if (ewmh_snapshot(c, root, self) != 63 ||
        ewmh_values(c, root, "_NET_CLIENT_LIST", XCB_ATOM_WINDOW,
                    p.clients, 2) != 2 || !p.clients[0] || !p.clients[1] ||
        p.clients[0] == p.clients[1] || p.clients[0] == root ||
        p.clients[1] == root ||
        (p.clients[0] != self && p.clients[1] != self))
        goto complete;
    p.other = p.clients[p.clients[0] == self ? 1 : 0];
    p.wm_state = ewmh_atom(c, "WM_STATE");
    p.change_state = ewmh_atom(c, "WM_CHANGE_STATE");
    p.protocols = ewmh_atom(c, "WM_PROTOCOLS");
    p.take_focus = ewmh_atom(c, "WM_TAKE_FOCUS");
    p.active = ewmh_atom(c, "_NET_ACTIVE_WINDOW");
    if (!p.wm_state || !p.change_state || !p.protocols || !p.take_focus ||
        !p.active || !lifecycle_read(&p, &r->initial, &viewable, &focused) ||
        r->initial.self_state != 1 || viewable != 1 || focused != self)
        goto complete;
    r->failure = lifecycle_events(&p, r, 0, &ignored);
    if (r->failure)
        goto complete;
    const char *title = ewmh_text(c, self, "WM_NAME", XCB_ATOM_STRING,
                                "Aether Terminal") ? "Aether Terminal" :
        ewmh_text(c, self, "WM_NAME", XCB_ATOM_STRING, "Aether Terminal 2") ?
            "Aether Terminal 2" : NULL;
    if (!title) {
        r->failure = LIFECYCLE_PRECONDITION;
        goto complete;
    }
    /* The unchanged title supplies a manager event time after F8 even when
     * the manager's event selection does not include client KeyPress. */
    r->bits = 1;
    r->stage = 2;
    if ((r->failure = lifecycle_checked(&p, xcb_change_property_checked(c,
            XCB_PROP_MODE_REPLACE, self, XCB_ATOM_WM_NAME, XCB_ATOM_STRING,
            8, strlen(title), title))) ||
        (r->failure = lifecycle_activate(&p, p.other)) ||
        (r->failure = lifecycle_wait(&p, r, &seen, 1, 1, p.other, 0)))
        goto restore;
    r->bits |= 2;
    r->stage = 3;
    if ((r->failure = lifecycle_events(&p, r, 0, &ignored)) ||
        (r->failure = lifecycle_activate(&p, self)) ||
        (r->failure = lifecycle_wait(&p, r, &seen, 1, 1, self, 1)))
        goto restore;
    r->bits |= 4;
    r->stage = 4;
    if ((r->failure = lifecycle_iconify(&p)) ||
        (r->failure = lifecycle_wait(&p, r, &seen, 3, 2, 0, 0)))
        goto restore;
    r->bits |= 8;
    r->stage = 5;
    if ((r->failure = lifecycle_wait(&p, r, &seen, 3, 0, 0, 0)))
        goto restore;
    r->bits |= 16;
    r->stage = 6;
    if ((r->failure = lifecycle_checked(&p, xcb_map_window_checked(c, self))) ||
        (r->failure = lifecycle_wait(&p, r, &seen, 1, 1, 0, 0)))
        goto restore;
    r->bits |= 32;
    r->stage = 7;
    if ((r->failure = lifecycle_activate(&p, self)) ||
        (r->failure = lifecycle_wait(&p, r, &seen, 1, 1, self, 0)))
        goto restore;
    r->bits |= 64;
    r->stage = 8;
    if ((r->failure = lifecycle_wait(&p, r, &r->final, 1, 1, self, 0)))
        goto restore;
    if (ewmh_snapshot(c, root, self) != 63) {
        r->failure = LIFECYCLE_MISMATCH;
        goto restore;
    }
    r->bits |= 128;
    r->stage = 0;
    r->restored = 1;
    goto complete;
restore:
    /* Recovery retains the failing stage and queued ordinary events. */
    if (!lifecycle_checked(&p, xcb_map_window_checked(c, self)) &&
        !lifecycle_activate(&p, self) &&
        !lifecycle_wait(&p, r, &r->final, 1, 1, self, 0))
        r->restored = 1;
complete:
    r->complete = 1;
}

static unsigned lifecycle_bits(const struct lifecycle_result *r)
{
    return r->bits | r->stage << 8 | r->failure << 12 |
        r->restored << 16;
}

static uint32_t lifecycle_color(const struct lifecycle_result *r,
                                 unsigned final, unsigned cell)
{
    const struct lifecycle_state *s = final ? &r->final : &r->initial;
    const uint32_t values[] = {s->count, s->current, s->self_state,
                               s->peer_state, s->active, s->peer_present};
    return cell < 6 && values[cell] < 256 ? values[cell] * 0x010101u : 0;
}
#endif
