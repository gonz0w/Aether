/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_TERMINAL_RESTART_H
#define AETHER_TERMINAL_RESTART_H

/* The private map-request log is independent of the manager's client list.
 * GrabServer serializes these three queued requests without a wait while held.
 * Only the two terminals in this diagnostic append once before their first map. */
static int restart_map(xcb_connection_t *c, xcb_window_t root, xcb_window_t self)
{
    static const char name[] = "_AETHER_RESTART_MAP_ORDER";
    xcb_intern_atom_reply_t *r = xcb_intern_atom_reply(
        c, xcb_intern_atom(c, 0, sizeof name - 1, name), NULL);
    xcb_atom_t property = r ? r->atom : XCB_NONE;
    free(r);
    if (!property)
        return 0;
    xcb_grab_server(c);
    xcb_change_property(c, XCB_PROP_MODE_APPEND, root, property,
                        XCB_ATOM_WINDOW, 32, 1, &self);
    xcb_map_window(c, self);
    xcb_ungrab_server(c);
    return 1;
}

/* Pack contiguous runs without crossing a clean cell or a glyph gap. */
static unsigned dirty_run(const unsigned char *row, unsigned left)
{
    unsigned n = 1;
    while (n < left && row[n])
        ++n;
    return n;
}

static unsigned ink_run(unsigned row, unsigned x)
{
    unsigned n = 1;
    while (x + n < 5 && (row & (16u >> (x + n))))
        ++n;
    return n;
}

struct restart_observer {
    uint32_t maps[2];
    uint32_t captured[2][6];
    unsigned counts[2][3];
    xcb_window_t support;
    unsigned phase, destroyed, baseline, focused;
};
static struct restart_observer restart_observer;

/* Reparenting maps a live client again. Only its original map may
 * request focus. After that the manager owns click focus and stacking. */
static int restart_initial_map(const xcb_map_notify_event_t *event,
                               xcb_window_t self, unsigned mapped)
{
    return !mapped && event->response_type == XCB_MAP_NOTIFY &&
           event->event == self && event->window == self;
}

/* Sample the server, not the frame decoration or a possibly stale FocusIn.
 * A different color after destruction rules out an old pre-Restart paint. */
static uint32_t restart_focus_color(void)
{
    if (!restart_observer.focused)
        return 0xe03576;
    return restart_observer.destroyed ? 0x63b7bb : 0x36ce71;
}

static void restart_focus(xcb_connection_t *c, xcb_window_t self)
{
    xcb_get_input_focus_reply_t *reply = xcb_get_input_focus_reply(
        c, xcb_get_input_focus(c), NULL);
    restart_observer.focused = reply && reply->focus == self;
    free(reply);
}

static int restart_pair(const uint32_t pair[2])
{
    return pair[0] && pair[1] && pair[0] != pair[1];
}

static int restart_equal(const uint32_t a[2], const uint32_t b[2])
{
    return a[0] == b[0] && a[1] == b[1];
}

static int restart_live(xcb_connection_t *c, xcb_window_t root,
                        const uint32_t clients[2])
{
    for (unsigned i = 0; i < 2; ++i) {
        xcb_get_window_attributes_reply_t *r = xcb_get_window_attributes_reply(
            c, xcb_get_window_attributes(c, clients[i]), NULL);
        int ok = r && r->map_state == XCB_MAP_STATE_VIEWABLE &&
                 ewmh_frame(c, root, clients[i]);
        free(r);
        if (!ok)
            return 0;
    }
    return 1;
}

/* Eight baseline bits, then eight independent post-Restart bits. The first
 * map request is A. The driver raises A last so stacking must be B,A. */
static unsigned restart_snapshot(xcb_connection_t *c, xcb_window_t root,
                                 xcb_window_t self,
                                 const xcb_key_press_event_t *key)
{
    struct restart_observer *o = &restart_observer;
    if (o->phase >= 2)
        return o->baseline;
    uint32_t maps[2] = {0}, clients[2] = {0}, stack[2] = {0}, support = 0;
    unsigned map_count = ewmh_values(c, root, "_AETHER_RESTART_MAP_ORDER",
                                      XCB_ATOM_WINDOW, maps, 2);
    int map_ok = map_count == 2 && restart_pair(maps) && maps[0] == self;
    unsigned list_count = ewmh_values(c, root, "_NET_CLIENT_LIST", XCB_ATOM_WINDOW,
                                       clients, 2);
    int list_ok = list_count == 2 && restart_equal(clients, maps);
    unsigned stack_count = ewmh_values(c, root, "_NET_CLIENT_LIST_STACKING",
                                        XCB_ATOM_WINDOW, stack, 2);
    int stack_ok = stack_count == 2 && stack[0] == maps[1] &&
                   stack[1] == maps[0] && ewmh_stacking(c, root, stack);
    memcpy(o->captured[o->phase], maps, sizeof maps);
    memcpy(o->captured[o->phase] + 2, clients, sizeof clients);
    memcpy(o->captured[o->phase] + 4, stack, sizeof stack);
    o->counts[o->phase][0] = map_count;
    o->counts[o->phase][1] = list_count;
    o->counts[o->phase][2] = stack_count;
    unsigned common = ewmh_snapshot(c, root, self);
    int support_ok = (common & 3) == 3 &&
        ewmh_values(c, root, "_NET_SUPPORTING_WM_CHECK", XCB_ATOM_WINDOW,
                    &support, 1) == 1;
    int key_ok = key->response_type == XCB_KEY_PRESS && key->event == self &&
                 key->root == root && key->same_screen && !key->state;
    unsigned bits = (map_ok ? 1 : 0) | (list_ok ? 2 : 0) |
                    (map_ok && stack_ok ? 4 : 0) |
                    (map_ok && restart_live(c, root, maps) ? 8 : 0) |
                    (support_ok ? 16 : 0) | ((common & 32) ? 32 : 0) |
                    ((common & 12) == 12 ? 64 : 0);
    if (!o->phase) {
        memcpy(o->maps, maps, sizeof maps);
        o->support = support;
        if (key_ok && support_ok) {
            uint32_t mask = XCB_EVENT_MASK_STRUCTURE_NOTIFY;
            xcb_generic_error_t *error = xcb_request_check(c,
                xcb_change_window_attributes_checked(c, support,
                    XCB_CW_EVENT_MASK, &mask));
            if (!error)
                bits |= 128;
            free(error);
        }
        o->baseline = bits;
        o->phase = 1;
        return bits;
    }
    /* Map/list identity comes from the stored pre-Restart client IDs. A valid
     * support self-reference alone cannot replace the observed destruction. */
    if (!restart_equal(maps, o->maps))
        bits &= ~1u;
    if (!restart_equal(clients, o->maps))
        bits &= ~2u;
    bits &= ~64u;
    if (o->destroyed == 1)
        bits |= 64;
    if (key_ok && o->baseline == 255 && (common & 12) == 12)
        bits |= 128;
    o->baseline |= bits << 8;
    o->phase = 2;
    return o->baseline;
}

/* Exact reply evidence uses two cells per XID without further X requests.
 * The first cell contains its high 24 bits, the second repeats its low byte.
 * A thirteenth cell contains map/list/stack element counts in its RGB bytes. */
static uint32_t restart_color(unsigned phase, unsigned cell)
{
    const struct restart_observer *o = &restart_observer;
    if (phase >= o->phase || phase >= 2 || cell >= 13)
        return 0;
    if (cell == 12)
        return o->counts[phase][0] << 16 | o->counts[phase][1] << 8 |
               o->counts[phase][2];
    uint32_t value = o->captured[phase][cell / 2];
    return cell & 1 ? (value & 255) * 0x010101u : value >> 8;
}

static int restart_destroy(const xcb_destroy_notify_event_t *event)
{
    struct restart_observer *o = &restart_observer;
    if (o->phase && event->window == o->support && event->event == o->support &&
        event->response_type == XCB_DESTROY_NOTIFY) {
        if (o->destroyed < 2)
            ++o->destroyed;
        return 1;
    }
    return 0;
}
#endif
