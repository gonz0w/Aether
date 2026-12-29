/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_TERMINAL_FULLSCREEN_H
#define AETHER_TERMINAL_FULLSCREEN_H
#include <poll.h>

/* The selected monitor remains published after exit. Restoration covers
 * fullscreen state and geometry, with that selection still visible. */
enum fullscreen_failure {
    FULLSCREEN_OK, FULLSCREEN_KEY, FULLSCREEN_PRECONDITION, FULLSCREEN_SEND,
    FULLSCREEN_TRANSPORT, FULLSCREEN_TIMEOUT, FULLSCREEN_MISMATCH
};
struct fullscreen_property {
    unsigned present, count;
    uint32_t values[16];
};
struct fullscreen_geometry {
    int x, y;
    unsigned width, height;
    uint32_t extents[4];
};
struct fullscreen_state {
    uint32_t count, current, full, selected, width_ok, height_ok, self, other;
    struct fullscreen_property state, peer_state, selection;
    struct fullscreen_geometry geometry, peer_geometry;
};
struct fullscreen_result {
    unsigned bits, stage, failure, restored, complete;
    struct fullscreen_state initial, final;
};
struct fullscreen_probe {
    xcb_connection_t *connection;
    xcb_window_t root, self, other;
    xcb_atom_t state, full, monitors;
    uint32_t width, height, original_width, original_height, clients[2];
};

static int fullscreen_property(struct fullscreen_probe *p, xcb_window_t window,
                                xcb_atom_t atom, xcb_atom_t type,
                                struct fullscreen_property *value)
{
    memset(value, 0, sizeof *value);
    xcb_get_property_reply_t *r = xcb_get_property_reply(p->connection,
        xcb_get_property(p->connection, 0, window, atom,
                         XCB_GET_PROPERTY_TYPE_ANY, 0, 16), NULL);
    if (!r)
        return 0;
    int missing = r->type == XCB_NONE && !r->format && !r->value_len &&
        !r->bytes_after && !r->length && !xcb_get_property_value_length(r);
    int valid = r->type == type && r->format == 32 && !r->bytes_after &&
        r->value_len <= 16 && r->length == r->value_len &&
        xcb_get_property_value_length(r) == (int)(r->value_len * 4);
    if (valid) {
        value->present = 1;
        value->count = r->value_len;
        if (value->count)
            memcpy(value->values, xcb_get_property_value(r), value->count * 4);
    }
    free(r);
    return missing || valid;
}

static int fullscreen_property_equal(const struct fullscreen_property *a,
                                      const struct fullscreen_property *b)
{
    return a->present == b->present && a->count == b->count &&
        !memcmp(a->values, b->values, a->count * 4);
}

static int fullscreen_state_equal(const struct fullscreen_property *a,
                                   const struct fullscreen_property *b)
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

static int fullscreen_geometry(struct fullscreen_probe *p, xcb_window_t window,
                                struct fullscreen_geometry *v)
{
    memset(v, 0, sizeof *v);
    xcb_window_t frame = ewmh_frame(p->connection, p->root, window);
    if (!frame || frame == window ||
        ewmh_values(p->connection, window, "_NET_FRAME_EXTENTS",
                    XCB_ATOM_CARDINAL, v->extents, 4) != 4)
        return 0;
    xcb_get_geometry_reply_t *fg = xcb_get_geometry_reply(p->connection,
        xcb_get_geometry(p->connection, frame), NULL);
    xcb_get_geometry_reply_t *cg = xcb_get_geometry_reply(p->connection,
        xcb_get_geometry(p->connection, window), NULL);
    xcb_translate_coordinates_reply_t *local = xcb_translate_coordinates_reply(
        p->connection, xcb_translate_coordinates(p->connection, window,
                                                  frame, 0, 0), NULL);
    xcb_translate_coordinates_reply_t *global = xcb_translate_coordinates_reply(
        p->connection, xcb_translate_coordinates(p->connection, window,
                                                  p->root, 0, 0), NULL);
    int valid = fg && cg && local && global && fg->root == p->root &&
        cg->root == p->root && !fg->border_width && !cg->border_width &&
        cg->width && cg->height && local->same_screen && global->same_screen &&
        local->dst_x >= 0 && local->dst_y >= 0 &&
        (unsigned)local->dst_x + cg->width <= fg->width &&
        (unsigned)local->dst_y + cg->height <= fg->height &&
        global->dst_x == (int)fg->x + local->dst_x &&
        global->dst_y == (int)fg->y + local->dst_y &&
        v->extents[0] == (unsigned)local->dst_x &&
        v->extents[1] == fg->width - (unsigned)local->dst_x - cg->width &&
        v->extents[2] == (unsigned)local->dst_y &&
        v->extents[3] == fg->height - (unsigned)local->dst_y - cg->height;
    if (valid) {
        v->x = global->dst_x;
        v->y = global->dst_y;
        v->width = cg->width;
        v->height = cg->height;
    }
    free(fg);
    free(cg);
    free(local);
    free(global);
    return valid;
}

static int fullscreen_geometry_equal(const struct fullscreen_geometry *a,
                                       const struct fullscreen_geometry *b)
{
    return a->x == b->x && a->y == b->y && a->width == b->width &&
        a->height == b->height &&
        !memcmp(a->extents, b->extents, sizeof a->extents);
}

static int fullscreen_read(struct fullscreen_probe *p,
                            struct fullscreen_state *s)
{
    uint32_t clients[2], viewport[2];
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
                    XCB_ATOM_CARDINAL, &s->self, 1) != 1 || s->self ||
        ewmh_values(p->connection, p->other, "_NET_WM_DESKTOP",
                    XCB_ATOM_CARDINAL, &s->other, 1) != 1 || s->other ||
        !fullscreen_property(p, p->self, p->state, XCB_ATOM_ATOM, &s->state) ||
        !fullscreen_property(p, p->other, p->state, XCB_ATOM_ATOM,
                             &s->peer_state) ||
        !fullscreen_property(p, p->self, p->monitors, XCB_ATOM_CARDINAL,
                             &s->selection) ||
        !fullscreen_geometry(p, p->self, &s->geometry) ||
        !fullscreen_geometry(p, p->other, &s->peer_geometry))
        return 0;
    for (unsigned i = 0; i < s->state.count; ++i) {
        s->full += s->state.values[i] == p->full;
        for (unsigned j = 0; j < i; ++j)
            if (s->state.values[i] == s->state.values[j])
                return 0;
    }
    for (unsigned i = 0; i < s->peer_state.count; ++i)
        if (s->peer_state.values[i] == p->full)
            return 0;
    if (s->selection.present) {
        if (s->selection.count != 4)
            return 0;
        for (unsigned i = 0; i < 4; ++i)
            if (s->selection.values[i])
                return 0;
        s->selected = 1;
    }
    s->width_ok = s->geometry.width == p->original_width;
    s->height_ok = s->geometry.height == p->original_height;
    return s->full <= 1;
}

/* State publication witnesses dispatch before settled geometry is checked. */
static int fullscreen_equal(const struct fullscreen_state *a,
                             const struct fullscreen_state *b,
                             unsigned geometry)
{
    return a->count == b->count && a->current == b->current &&
        a->full == b->full && a->selected == b->selected &&
        a->self == b->self && a->other == b->other &&
        fullscreen_state_equal(&a->state, &b->state) &&
        fullscreen_property_equal(&a->peer_state, &b->peer_state) &&
        fullscreen_property_equal(&a->selection, &b->selection) &&
        (!(geometry & 1) ||
         fullscreen_geometry_equal(&a->geometry, &b->geometry)) &&
        (!(geometry & 2) ||
         fullscreen_geometry_equal(&a->peer_geometry, &b->peer_geometry));
}

static unsigned fullscreen_checked(struct fullscreen_probe *p,
                                    xcb_void_cookie_t cookie)
{
    if (xcb_flush(p->connection) <= 0 ||
        xcb_connection_has_error(p->connection))
        return FULLSCREEN_TRANSPORT;
    xcb_generic_error_t *error = xcb_request_check(p->connection, cookie);
    if (error) {
        free(error);
        return FULLSCREEN_SEND;
    }
    return xcb_connection_has_error(p->connection) ?
        FULLSCREEN_TRANSPORT : FULLSCREEN_OK;
}

static unsigned fullscreen_request(struct fullscreen_probe *p,
                                    unsigned monitor, unsigned value)
{
    xcb_client_message_event_t message = {
        .response_type = XCB_CLIENT_MESSAGE, .format = 32,
        .window = p->self, .type = monitor ? p->monitors : p->state};
    if (monitor) {
        message.data.data32[0] = value;
        message.data.data32[4] = 2;
    } else {
        message.data.data32[0] = value;
        message.data.data32[1] = p->full;
        message.data.data32[3] = 2;
    }
    return fullscreen_checked(p, xcb_send_event_checked(p->connection, 0,
        p->root, XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT |
        XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY, (const char *)&message));
}

static unsigned fullscreen_wait(struct fullscreen_probe *p,
                                 const struct fullscreen_state *expected,
                                 struct fullscreen_state *seen,
                                 unsigned geometry)
{
    unsigned consecutive = 0;
    for (unsigned i = 0; i < 48; ++i) {
        if (poll(NULL, 0, 10) || xcb_connection_has_error(p->connection))
            return FULLSCREEN_TRANSPORT;
        consecutive = fullscreen_read(p, seen) &&
            fullscreen_equal(seen, expected, geometry) ? consecutive + 1 : 0;
        if (consecutive == 2)
            return FULLSCREEN_OK;
    }
    return FULLSCREEN_TIMEOUT;
}

static void fullscreen_observe(xcb_connection_t *c, xcb_window_t root,
                                xcb_window_t self,
                                const xcb_key_press_event_t *key,
                                struct fullscreen_result *r)
{
    struct fullscreen_probe p = {.connection = c, .root = root, .self = self};
    struct fullscreen_state expected, seen;
    memset(r, 0, sizeof *r);
    r->stage = 1;
    r->failure = FULLSCREEN_KEY;
    if (key->response_type != XCB_KEY_PRESS || key->event != self ||
        key->root != root || !key->same_screen || key->state)
        goto complete;
    r->failure = FULLSCREEN_PRECONDITION;
    if (ewmh_snapshot(c, root, self) != 63 ||
        ewmh_values(c, root, "_NET_CLIENT_LIST", XCB_ATOM_WINDOW,
                    p.clients, 2) != 2 || !p.clients[0] || !p.clients[1] ||
        p.clients[0] == p.clients[1] ||
        (p.clients[0] != self && p.clients[1] != self))
        goto complete;
    p.other = p.clients[p.clients[0] == self ? 1 : 0];
    p.state = ewmh_atom(c, "_NET_WM_STATE");
    p.full = ewmh_atom(c, "_NET_WM_STATE_FULLSCREEN");
    p.monitors = ewmh_atom(c, "_NET_WM_FULLSCREEN_MONITORS");
    uint32_t supported[128];
    unsigned n = ewmh_values(c, root, "_NET_SUPPORTED", XCB_ATOM_ATOM,
                             supported, 128), found = 0;
    for (unsigned i = 0; i < n; ++i)
        found += supported[i] == p.monitors;
    xcb_get_geometry_reply_t *geometry = xcb_get_geometry_reply(c,
        xcb_get_geometry(c, root), NULL);
    if (geometry && geometry->root == root && !geometry->border_width &&
        geometry->width && geometry->height) {
        p.width = geometry->width;
        p.height = geometry->height;
    }
    free(geometry);
    if (!p.state || !p.full || !p.monitors || found != 1 || !p.width ||
        !fullscreen_read(&p, &r->initial) || r->initial.full ||
        r->initial.selected || r->initial.state.count >= 16)
        goto complete;
    p.original_width = r->initial.geometry.width;
    p.original_height = r->initial.geometry.height;
    r->initial.width_ok = r->initial.height_ok = 1;
    expected = r->initial;
    r->bits = 1;
    r->stage = 2;
    expected.selected = expected.selection.present = 1;
    expected.selection.count = 4;
    if ((r->failure = fullscreen_request(&p, 1, 0)) ||
        (r->failure = fullscreen_wait(&p, &expected, &seen, 3)))
        goto restore;
    r->bits |= 2;
    r->stage = 3;
    expected.full = 1;
    expected.state.present = 1;
    expected.state.values[expected.state.count++] = p.full;
    /* The changed fullscreen state witnesses dispatch after the invalid
     * monitor request. An unchanged selection alone cannot acknowledge it. */
    if ((r->failure = fullscreen_request(&p, 1, UINT32_MAX)) ||
        (r->failure = fullscreen_request(&p, 0, 1)) ||
        (r->failure = fullscreen_wait(&p, &expected, &seen, 0)))
        goto restore;
    r->bits |= 4;
    r->stage = 4;
    expected.geometry.x = expected.geometry.y = 0;
    expected.geometry.width = p.width;
    expected.geometry.height = p.height;
    memset(expected.geometry.extents, 0, sizeof expected.geometry.extents);
    if ((r->failure = fullscreen_wait(&p, &expected, &seen, 3)))
        goto restore;
    r->bits |= 8;
    r->stage = 5;
    expected.full = 0;
    expected.state = r->initial.state;
    if ((r->failure = fullscreen_request(&p, 0, 0)) ||
        (r->failure = fullscreen_wait(&p, &expected, &seen, 0)))
        goto restore;
    r->bits |= 16;
    r->stage = 6;
    expected.geometry = r->initial.geometry;
    if ((r->failure = fullscreen_wait(&p, &expected, &seen, 1)))
        goto restore;
    r->bits |= 32;
    r->stage = 7;
    if ((r->failure = fullscreen_wait(&p, &expected, &seen, 3)))
        goto restore;
    r->bits |= 64;
    r->stage = 8;
    if ((r->failure = fullscreen_wait(&p, &expected, &r->final, 3)))
        goto restore;
    if (ewmh_snapshot(c, root, self) != 63) {
        r->failure = FULLSCREEN_MISMATCH;
        goto restore;
    }
    r->bits |= 128;
    r->stage = 0;
    r->failure = FULLSCREEN_OK;
    r->restored = 1;
    goto complete;
restore:
    /* Do not write the manager's selection property. Exit fullscreen and
     * retain the failed stage even when geometry/state restoration succeeds. */
    expected = r->initial;
    if (r->bits & 2) {
        expected.selected = expected.selection.present = 1;
        expected.selection.count = 4;
    }
    if (!fullscreen_request(&p, 0, 0) &&
        !fullscreen_wait(&p, &expected, &r->final, 3))
        r->restored = 1;
complete:
    r->complete = 1;
}

static unsigned fullscreen_bits(const struct fullscreen_result *r)
{
    return r->bits | r->stage << 8 | r->failure << 12 |
        r->restored << 16;
}

static uint32_t fullscreen_color(const struct fullscreen_result *r,
                                  unsigned final, unsigned cell)
{
    const struct fullscreen_state *s = final ? &r->final : &r->initial;
    const uint32_t values[] = {s->count, s->current, s->full, s->selected,
                               s->width_ok, s->height_ok};
    return cell < 6 && values[cell] < 256 ? values[cell] * 0x010101u : 0;
}
#endif
