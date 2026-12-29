/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_TERMINAL_WORKAREAS_H
#define AETHER_TERMINAL_WORKAREAS_H
#include <poll.h>

/* A separate one-desktop fixture owns only its two strut properties and its
 * temporary sticky state. Changed state and workarea publications witness
 * progress before the next mutation. */
enum workareas_failure {
    WORKAREAS_OK, WORKAREAS_KEY, WORKAREAS_PRECONDITION, WORKAREAS_SEND,
    WORKAREAS_TRANSPORT, WORKAREAS_TIMEOUT, WORKAREAS_MISMATCH
};
struct workareas_property {
    unsigned present, count;
    uint32_t values[16];
};
struct workareas_state {
    uint32_t count, current, top, sticky, legacy, partial, self, other;
    struct workareas_property state, peer_state, strut, partial_strut;
};
struct workareas_result {
    unsigned bits, stage, failure, restored, complete;
    struct workareas_state initial, final;
};
struct workareas_probe {
    xcb_connection_t *connection;
    xcb_window_t root, self, other;
    xcb_atom_t state, sticky, strut, partial;
    uint32_t width, height, clients[2];
};

/* Missing and malformed replies are different. A zero-length typed property
 * remains present, so restoration also checks its original representation. */
static int workareas_property(struct workareas_probe *p, xcb_window_t window,
                               xcb_atom_t atom, xcb_atom_t type,
                               struct workareas_property *value)
{
    memset(value, 0, sizeof *value);
    xcb_get_property_reply_t *reply = xcb_get_property_reply(p->connection,
        xcb_get_property(p->connection, 0, window, atom,
                         XCB_GET_PROPERTY_TYPE_ANY, 0, 16), NULL);
    if (!reply)
        return 0;
    int missing = reply->type == XCB_NONE && !reply->format &&
        !reply->value_len && !reply->bytes_after && !reply->length &&
        !xcb_get_property_value_length(reply);
    int valid = reply->type == type && reply->format == 32 &&
        !reply->bytes_after && reply->value_len <= 16 &&
        reply->length == reply->value_len &&
        xcb_get_property_value_length(reply) == (int)(reply->value_len * 4);
    if (valid) {
        value->present = 1;
        value->count = reply->value_len;
        if (value->count)
            memcpy(value->values, xcb_get_property_value(reply),
                   value->count * 4);
    }
    free(reply);
    return missing || valid;
}

static int workareas_property_equal(const struct workareas_property *a,
                                     const struct workareas_property *b)
{
    return a->present == b->present && a->count == b->count &&
        !memcmp(a->values, b->values, a->count * 4);
}

static int workareas_state_equal(const struct workareas_property *a,
                                  const struct workareas_property *b)
{
    if (a->present != b->present || a->count != b->count)
        return 0;
    for (unsigned i = 0; i < a->count; ++i) {
        unsigned matches = 0;
        for (unsigned j = 0; j < b->count; ++j)
            matches += a->values[i] == b->values[j];
        if (matches != 1)
            return 0;
    }
    return 1;
}

static int workareas_read(struct workareas_probe *p, struct workareas_state *s)
{
    uint32_t clients[2], work[4], viewport[2];
    struct workareas_property legacy, partial;
    memset(s, 0, sizeof *s);
    if (ewmh_values(p->connection, p->root, "_NET_CLIENT_LIST",
                    XCB_ATOM_WINDOW, clients, 2) != 2 ||
        memcmp(clients, p->clients, sizeof clients) ||
        ewmh_values(p->connection, p->root, "_NET_NUMBER_OF_DESKTOPS",
                    XCB_ATOM_CARDINAL, &s->count, 1) != 1 || s->count != 1 ||
        ewmh_values(p->connection, p->root, "_NET_CURRENT_DESKTOP",
                    XCB_ATOM_CARDINAL, &s->current, 1) != 1 || s->current ||
        ewmh_values(p->connection, p->root, "_NET_DESKTOP_VIEWPORT",
                    XCB_ATOM_CARDINAL, viewport, 2) != 2 ||
        viewport[0] || viewport[1] ||
        ewmh_values(p->connection, p->self, "_NET_WM_DESKTOP",
                    XCB_ATOM_CARDINAL, &s->self, 1) != 1 ||
        ewmh_values(p->connection, p->other, "_NET_WM_DESKTOP",
                    XCB_ATOM_CARDINAL, &s->other, 1) != 1 || s->other ||
        ewmh_values(p->connection, p->root, "_NET_WORKAREA",
                    XCB_ATOM_CARDINAL, work, 4) != 4 ||
        work[0] || work[1] >= p->height || work[2] != p->width ||
        work[3] != p->height - work[1] ||
        !workareas_property(p, p->self, p->state, XCB_ATOM_ATOM, &s->state) ||
        !workareas_property(p, p->other, p->state, XCB_ATOM_ATOM,
                            &s->peer_state) ||
        !workareas_property(p, p->self, p->strut, XCB_ATOM_CARDINAL,
                            &s->strut) ||
        !workareas_property(p, p->self, p->partial, XCB_ATOM_CARDINAL,
                            &s->partial_strut) ||
        !workareas_property(p, p->other, p->strut, XCB_ATOM_CARDINAL,
                            &legacy) || legacy.present ||
        !workareas_property(p, p->other, p->partial, XCB_ATOM_CARDINAL,
                            &partial) || partial.present)
        return 0;
    s->top = work[1];
    s->legacy = s->strut.present;
    s->partial = s->partial_strut.present;
    for (unsigned i = 0; i < s->state.count; ++i) {
        s->sticky += s->state.values[i] == p->sticky;
        for (unsigned j = 0; j < i; ++j)
            if (s->state.values[i] == s->state.values[j])
                return 0;
    }
    for (unsigned i = 0; i < s->peer_state.count; ++i)
        if (s->peer_state.values[i] == p->sticky)
            return 0;
    return s->sticky <= 1 &&
        s->self == (s->sticky ? UINT32_MAX : 0);
}

static int workareas_equal(const struct workareas_state *a,
                            const struct workareas_state *b)
{
    return a->count == b->count && a->current == b->current &&
        a->top == b->top && a->sticky == b->sticky &&
        a->legacy == b->legacy && a->partial == b->partial &&
        a->self == b->self && a->other == b->other &&
        workareas_state_equal(&a->state, &b->state) &&
        workareas_property_equal(&a->peer_state, &b->peer_state) &&
        workareas_property_equal(&a->strut, &b->strut) &&
        workareas_property_equal(&a->partial_strut, &b->partial_strut);
}

static unsigned workareas_checked(struct workareas_probe *p,
                                   xcb_void_cookie_t cookie)
{
    if (xcb_flush(p->connection) <= 0 ||
        xcb_connection_has_error(p->connection))
        return WORKAREAS_TRANSPORT;
    xcb_generic_error_t *error = xcb_request_check(p->connection, cookie);
    if (error) {
        free(error);
        return WORKAREAS_SEND;
    }
    return xcb_connection_has_error(p->connection) ?
        WORKAREAS_TRANSPORT : WORKAREAS_OK;
}

static unsigned workareas_sticky(struct workareas_probe *p, unsigned add)
{
    xcb_client_message_event_t message = {
        .response_type = XCB_CLIENT_MESSAGE, .format = 32,
        .window = p->self, .type = p->state,
        .data.data32 = {add, p->sticky, 0, 2, 0}};
    return workareas_checked(p, xcb_send_event_checked(p->connection, 0,
        p->root, XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT |
        XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY, (const char *)&message));
}

static unsigned workareas_change(struct workareas_probe *p, unsigned partial,
                                  const struct workareas_property *value)
{
    xcb_atom_t atom = partial ? p->partial : p->strut;
    return workareas_checked(p, value->present ?
        xcb_change_property_checked(p->connection, XCB_PROP_MODE_REPLACE,
            p->self, atom, XCB_ATOM_CARDINAL, 32, value->count, value->values) :
        xcb_delete_property_checked(p->connection, p->self, atom));
}

static unsigned workareas_wait(struct workareas_probe *p,
                                const struct workareas_state *expected,
                                struct workareas_state *seen)
{
    unsigned consecutive = 0;
    for (unsigned i = 0; i < 48; ++i) {
        if (poll(NULL, 0, 10) || xcb_connection_has_error(p->connection))
            return WORKAREAS_TRANSPORT;
        consecutive = workareas_read(p, seen) &&
            workareas_equal(seen, expected) ? consecutive + 1 : 0;
        if (consecutive == 2)
            return WORKAREAS_OK;
    }
    return WORKAREAS_TIMEOUT;
}

static void workareas_observe(xcb_connection_t *c, xcb_window_t root,
                               xcb_window_t self,
                               const xcb_key_press_event_t *key,
                               struct workareas_result *r)
{
    struct workareas_probe p = {.connection = c, .root = root, .self = self};
    struct workareas_state expected, seen;
    memset(r, 0, sizeof *r);
    r->stage = 1;
    r->failure = WORKAREAS_KEY;
    if (key->response_type != XCB_KEY_PRESS || key->event != self ||
        key->root != root || !key->same_screen || key->state)
        goto complete;
    r->failure = WORKAREAS_PRECONDITION;
    if (ewmh_snapshot(c, root, self) != 63 ||
        ewmh_values(c, root, "_NET_CLIENT_LIST", XCB_ATOM_WINDOW,
                    p.clients, 2) != 2 || !p.clients[0] || !p.clients[1] ||
        p.clients[0] == p.clients[1] ||
        (p.clients[0] != self && p.clients[1] != self))
        goto complete;
    p.other = p.clients[p.clients[0] == self ? 1 : 0];
    p.state = ewmh_atom(c, "_NET_WM_STATE");
    p.sticky = ewmh_atom(c, "_NET_WM_STATE_STICKY");
    p.strut = ewmh_atom(c, "_NET_WM_STRUT");
    p.partial = ewmh_atom(c, "_NET_WM_STRUT_PARTIAL");
    xcb_get_geometry_reply_t *geometry = xcb_get_geometry_reply(c,
        xcb_get_geometry(c, root), NULL);
    if (geometry && geometry->root == root && !geometry->border_width &&
        geometry->width >= 4 && geometry->height > 24) {
        p.width = geometry->width;
        p.height = geometry->height;
    }
    free(geometry);
    if (!p.state || !p.sticky || !p.strut || !p.partial || !p.width ||
        !workareas_read(&p, &r->initial) || r->initial.top ||
        r->initial.sticky || r->initial.legacy || r->initial.partial ||
        r->initial.state.count >= 16)
        goto complete;
    expected = r->initial;
    r->bits = 1;
    r->stage = 2;
    expected.sticky = 1;
    expected.self = UINT32_MAX;
    expected.state.present = 1;
    expected.state.values[expected.state.count++] = p.sticky;
    if ((r->failure = workareas_sticky(&p, 1)) ||
        (r->failure = workareas_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 2;
    r->stage = 3;
    expected.top = 12;
    expected.legacy = expected.strut.present = 1;
    expected.strut.count = 4;
    expected.strut.values[2] = 12;
    if ((r->failure = workareas_change(&p, 0, &expected.strut)) ||
        (r->failure = workareas_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 4;
    r->stage = 4;
    expected.top = 24;
    expected.partial = expected.partial_strut.present = 1;
    expected.partial_strut.count = 12;
    expected.partial_strut.values[2] = 24;
    expected.partial_strut.values[8] = p.width / 4;
    expected.partial_strut.values[9] = p.width / 2 - 1;
    if ((r->failure = workareas_change(&p, 1, &expected.partial_strut)) ||
        (r->failure = workareas_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 8;
    r->stage = 5;
    /* The changed partial publication follows the hidden legacy mutation.
     * No intermediate unchanged workarea is treated as an acknowledgement. */
    expected.strut.values[2] = 16;
    expected.top = expected.partial_strut.values[2] = 20;
    if ((r->failure = workareas_change(&p, 0, &expected.strut)) ||
        (r->failure = workareas_change(&p, 1, &expected.partial_strut)) ||
        (r->failure = workareas_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 16;
    r->stage = 6;
    expected.top = 16;
    expected.partial = 0;
    memset(&expected.partial_strut, 0, sizeof expected.partial_strut);
    if ((r->failure = workareas_change(&p, 1, &expected.partial_strut)) ||
        (r->failure = workareas_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 32;
    r->stage = 7;
    expected.top = expected.legacy = 0;
    memset(&expected.strut, 0, sizeof expected.strut);
    if ((r->failure = workareas_change(&p, 0, &expected.strut)) ||
        (r->failure = workareas_wait(&p, &expected, &seen)))
        goto restore;
    r->bits |= 64;
    r->stage = 8;
    if ((r->failure = workareas_sticky(&p, 0)) ||
        (r->failure = workareas_wait(&p, &r->initial, &r->final)))
        goto restore;
    if (!workareas_property_equal(&r->final.state, &r->initial.state) ||
        ewmh_snapshot(c, root, self) != 63) {
        r->failure = WORKAREAS_MISMATCH;
        goto restore;
    }
    r->bits |= 128;
    r->stage = 0;
    r->failure = WORKAREAS_OK;
    r->restored = 1;
    goto complete;
restore:
    /* Always attempt each owned cleanup. Preserve the failed phase and bits. */
    {
        unsigned failed = workareas_change(&p, 1, &r->initial.partial_strut);
        failed |= workareas_change(&p, 0, &r->initial.strut);
        failed |= workareas_sticky(&p, 0);
        if (!failed && !workareas_wait(&p, &r->initial, &r->final) &&
            workareas_property_equal(&r->final.state, &r->initial.state))
            r->restored = 1;
    }
complete:
    r->complete = 1;
}

static unsigned workareas_bits(const struct workareas_result *r)
{
    return r->bits | r->stage << 8 | r->failure << 12 |
        r->restored << 16;
}

static uint32_t workareas_color(const struct workareas_result *r,
                                 unsigned final, unsigned cell)
{
    const struct workareas_state *s = final ? &r->final : &r->initial;
    const uint32_t values[] = {s->count, s->current, s->top, s->sticky,
                               s->legacy, s->partial};
    return cell < 6 && values[cell] < 256 ? values[cell] * 0x010101u : 0;
}
#endif
