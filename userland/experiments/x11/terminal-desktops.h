/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_TERMINAL_DESKTOPS_H
#define AETHER_TERMINAL_DESKTOPS_H
#include <poll.h>

/* The separate two-client probe uses listed targets. Changed publications
 * from later requests are FIFO barriers for the refused count requests. */
enum desktops_failure {
    DESKTOPS_OK, DESKTOPS_KEY, DESKTOPS_PRECONDITION, DESKTOPS_SEND,
    DESKTOPS_TRANSPORT, DESKTOPS_TIMEOUT, DESKTOPS_MISMATCH
};
struct desktops_state {
    uint32_t count, current, self, other, viewports, workareas;
};
struct desktops_result {
    unsigned bits, stage, failure, restored, complete;
    struct desktops_state initial, final;
};
struct desktops_probe {
    xcb_connection_t *connection;
    xcb_window_t root, self, other;
    xcb_atom_t count, current, desk;
};

static int desktops_read(struct desktops_probe *p, struct desktops_state *s)
{
    uint32_t viewports[32], workareas[64];
    memset(s, 0, sizeof *s);
    if (ewmh_values(p->connection, p->root, "_NET_NUMBER_OF_DESKTOPS",
                    XCB_ATOM_CARDINAL, &s->count, 1) != 1 ||
        !s->count || s->count > 16 ||
        ewmh_values(p->connection, p->root, "_NET_CURRENT_DESKTOP",
                    XCB_ATOM_CARDINAL, &s->current, 1) != 1 ||
        ewmh_values(p->connection, p->self, "_NET_WM_DESKTOP",
                    XCB_ATOM_CARDINAL, &s->self, 1) != 1 ||
        ewmh_values(p->connection, p->other, "_NET_WM_DESKTOP",
                    XCB_ATOM_CARDINAL, &s->other, 1) != 1)
        return 0;
    s->viewports = ewmh_values(p->connection, p->root, "_NET_DESKTOP_VIEWPORT",
                               XCB_ATOM_CARDINAL, viewports, 32);
    s->workareas = ewmh_values(p->connection, p->root, "_NET_WORKAREA",
                               XCB_ATOM_CARDINAL, workareas, 64);
    return s->current < s->count && s->self < s->count && s->other < s->count &&
           s->viewports == s->count * 2 && s->workareas == s->count * 4;
}

static int desktops_equal(const struct desktops_state *s,
                           const struct desktops_state *expected)
{
    return s->count == expected->count && s->current == expected->current &&
           s->self == expected->self && s->other == expected->other &&
           s->viewports == expected->count * 2 &&
           s->workareas == expected->count * 4;
}

static unsigned desktops_send(struct desktops_probe *p, xcb_window_t target,
                               xcb_atom_t kind, uint32_t value)
{
    xcb_client_message_event_t message = {
        .response_type = XCB_CLIENT_MESSAGE, .format = 32,
        .window = target, .type = kind, .data.data32 = {value, 0, 0, 0, 0}};
    if (kind == p->desk)
        message.data.data32[1] = 2;
    xcb_void_cookie_t sent = xcb_send_event_checked(p->connection, 0, p->root,
        XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT | XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY,
        (const char *)&message);
    if (xcb_flush(p->connection) <= 0 ||
        xcb_connection_has_error(p->connection))
        return DESKTOPS_TRANSPORT;
    xcb_generic_error_t *error = xcb_request_check(p->connection, sent);
    if (error) {
        free(error);
        return DESKTOPS_SEND;
    }
    return xcb_connection_has_error(p->connection) ?
        DESKTOPS_TRANSPORT : DESKTOPS_OK;
}

static unsigned desktops_wait(struct desktops_probe *p,
                               const struct desktops_state *expected,
                               struct desktops_state *seen)
{
    unsigned consecutive = 0;
    for (unsigned i = 0; i < 48; ++i) {
        if (poll(NULL, 0, 10) || xcb_connection_has_error(p->connection))
            return DESKTOPS_TRANSPORT;
        consecutive = desktops_read(p, seen) &&
            desktops_equal(seen, expected) ? consecutive + 1 : 0;
        if (consecutive == 2)
            return DESKTOPS_OK;
    }
    return DESKTOPS_TIMEOUT;
}

static void desktops_observe(xcb_connection_t *c, xcb_window_t root,
                              xcb_window_t self,
                              const xcb_key_press_event_t *key,
                              struct desktops_result *r)
{
    struct desktops_probe p = {.connection = c, .root = root, .self = self};
    struct desktops_state expected, seen;
    uint32_t clients[2];
    memset(r, 0, sizeof *r);
    r->stage = 1;
    r->failure = DESKTOPS_KEY;
    if (key->response_type != XCB_KEY_PRESS || key->event != self ||
        key->root != root || !key->same_screen || key->state)
        goto complete;
    r->failure = DESKTOPS_PRECONDITION;
    if (ewmh_snapshot(c, root, self) != 63 ||
        ewmh_values(c, root, "_NET_CLIENT_LIST", XCB_ATOM_WINDOW,
                    clients, 2) != 2 || !clients[0] || !clients[1] ||
        clients[0] == clients[1] ||
        (clients[0] != self && clients[1] != self))
        goto complete;
    p.other = clients[clients[0] == self ? 1 : 0];
    p.count = ewmh_atom(c, "_NET_NUMBER_OF_DESKTOPS");
    p.current = ewmh_atom(c, "_NET_CURRENT_DESKTOP");
    p.desk = ewmh_atom(c, "_NET_WM_DESKTOP");
    if (!p.count || !p.current || !p.desk ||
        !desktops_read(&p, &r->initial) || r->initial.count >= 16 ||
        r->initial.self != r->initial.current ||
        r->initial.other != r->initial.current)
        goto complete;
    expected = r->initial;
    r->bits = 1;
    r->stage = 2;
    ++expected.count;
    if ((r->failure = desktops_send(&p, root, p.count, expected.count)) ||
        (r->failure = desktops_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 2;
    r->stage = 3;
    expected.current = r->initial.count;
    if ((r->failure = desktops_send(&p, root, p.current, expected.current)) ||
        (r->failure = desktops_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 4;
    r->stage = 4;
    /* Returning current to a listed index cannot regrow a wrong shrink. */
    expected.current = r->initial.current;
    if ((r->failure = desktops_send(&p, root, p.count, r->initial.count)) ||
        (r->failure = desktops_send(&p, root, p.current, expected.current)) ||
        (r->failure = desktops_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 8;
    r->stage = 5;
    expected.other = r->initial.count;
    if ((r->failure = desktops_send(&p, p.other, p.desk, expected.other)) ||
        (r->failure = desktops_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 16;
    r->stage = 6;
    /* The changed client property follows shrink on the manager connection.
     * Returning to its original listed desk cannot regrow a wrong shrink. */
    expected.other = r->initial.other;
    if ((r->failure = desktops_send(&p, root, p.count, r->initial.count)) ||
        (r->failure = desktops_send(&p, p.other, p.desk, expected.other)) ||
        (r->failure = desktops_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 32;
    r->stage = 7;
    expected = r->initial;
    if ((r->failure = desktops_send(&p, root, p.count, expected.count)) ||
        (r->failure = desktops_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 64;
    r->stage = 8;
    if (!desktops_read(&p, &r->final) ||
        !desktops_equal(&r->final, &r->initial)) {
        r->failure = DESKTOPS_MISMATCH;
        goto restore;
    }
    r->bits |= 128;
    r->failure = DESKTOPS_OK;
    r->stage = 0;
    r->restored = 1;
    goto complete;
restore:
    /* Recovery retains the original phase/failure and never retries a test. */
    if (!desktops_send(&p, root, p.current, r->initial.current) &&
        !desktops_send(&p, p.other, p.desk, r->initial.other) &&
        !desktops_send(&p, root, p.count, r->initial.count) &&
        !desktops_wait(&p, &r->initial, &r->final))
        r->restored = 1;
complete:
    r->complete = 1;
}

static unsigned desktops_bits(const struct desktops_result *r)
{
    return r->bits | r->stage << 8 | r->failure << 12 |
           r->restored << 16;
}

static uint32_t desktops_color(const struct desktops_result *r,
                               unsigned final, unsigned cell)
{
    const struct desktops_state *s = final ? &r->final : &r->initial;
    const uint32_t values[] = {s->count, s->current, s->self, s->other,
                               s->viewports, s->workareas};
    return cell < 6 && values[cell] < 256 ? values[cell] * 0x010101u : 0;
}
#endif
