/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_TERMINAL_EWMH_H
#define AETHER_TERMINAL_EWMH_H

/* The opt-in observer uses the terminal's existing X connection. Bounds cover
 * this two-client fixture. Failed or oversized replies leave their bit clear. */
static xcb_atom_t ewmh_atom(xcb_connection_t *c, const char *name)
{
    xcb_intern_atom_reply_t *r = xcb_intern_atom_reply(
        c, xcb_intern_atom(c, 1, strlen(name), name), NULL);
    xcb_atom_t result = r ? r->atom : XCB_NONE;
    free(r);
    return result;
}

static unsigned ewmh_values(xcb_connection_t *c, xcb_window_t w,
                            const char *name, xcb_atom_t type,
                            uint32_t *values, unsigned capacity)
{
    xcb_atom_t property = ewmh_atom(c, name);
    if (!property || !type || !capacity)
        return 0;
    xcb_get_property_reply_t *r = xcb_get_property_reply(
        c, xcb_get_property(c, 0, w, property, type, 0, capacity), NULL);
    unsigned count = 0;
    if (r && r->type == type && r->format == 32 && !r->bytes_after &&
        r->value_len && r->value_len <= capacity && r->length == r->value_len &&
        xcb_get_property_value_length(r) == (int)(r->value_len * 4)) {
        count = r->value_len;
        memcpy(values, xcb_get_property_value(r), count * 4);
    }
    free(r);
    return count;
}

static int ewmh_text(xcb_connection_t *c, xcb_window_t w,
                     const char *name, xcb_atom_t type, const char *expected)
{
    xcb_atom_t property = ewmh_atom(c, name);
    if (!property || !type)
        return 0;
    xcb_get_property_reply_t *r = xcb_get_property_reply(
        c, xcb_get_property(c, 0, w, property, type, 0, 8), NULL);
    size_t size = strlen(expected);
    int ok = r && r->type == type && r->format == 8 && !r->bytes_after &&
             r->value_len == size && size <= 32 && r->length == (size + 3) / 4 &&
             xcb_get_property_value_length(r) == (int)size &&
             !memcmp(xcb_get_property_value(r), expected, size);
    free(r);
    return ok;
}

static xcb_window_t ewmh_frame(xcb_connection_t *c, xcb_window_t root,
                                xcb_window_t window)
{
    for (unsigned depth = 0; depth < 8 && window && window != root; ++depth) {
        xcb_query_tree_reply_t *r = xcb_query_tree_reply(
            c, xcb_query_tree(c, window), NULL);
        if (!r)
            return XCB_NONE;
        xcb_window_t parent = r->root == root ? r->parent : XCB_NONE;
        free(r);
        if (parent == root)
            return window;
        if (parent == window)
            return XCB_NONE;
        window = parent;
    }
    return XCB_NONE;
}

static int ewmh_stacking(xcb_connection_t *c, xcb_window_t root,
                         const uint32_t clients[2])
{
    xcb_window_t first = ewmh_frame(c, root, clients[0]);
    xcb_window_t second = ewmh_frame(c, root, clients[1]);
    if (!first || !second || first == second)
        return 0;
    xcb_query_tree_reply_t *r = xcb_query_tree_reply(
        c, xcb_query_tree(c, root), NULL);
    int ok = 0;
    if (r && r->root == root && r->parent == XCB_NONE &&
        r->children_len <= 128 && r->length == r->children_len &&
        xcb_query_tree_children_length(r) == r->children_len) {
        xcb_window_t *children = xcb_query_tree_children(r);
        unsigned a = 128, b = 128;
        for (unsigned i = 0; i < r->children_len; ++i) {
            if (children[i] == first)
                a = i;
            if (children[i] == second)
                b = i;
        }
        ok = a < b && b < r->children_len;
    }
    free(r);
    return ok;
}

/* Bits 0..5 report check-window ancestry/self-reference, UTF8 name, selected
 * supported atoms, two named clients, server stacking and active input focus. */
static unsigned ewmh_snapshot(xcb_connection_t *c, xcb_window_t root,
                               xcb_window_t self)
{
    uint32_t check = 0, back = 0, clients[2], stacking[2], active = 0;
    unsigned bits = 0;
    if (ewmh_values(c, root, "_NET_SUPPORTING_WM_CHECK", XCB_ATOM_WINDOW,
                    &check, 1) == 1 && check && check != root &&
        ewmh_values(c, check, "_NET_SUPPORTING_WM_CHECK", XCB_ATOM_WINDOW,
                    &back, 1) == 1 && back == check &&
        ewmh_frame(c, root, check) == check)
        bits |= 1;
    if ((bits & 1) && ewmh_text(c, check, "_NET_WM_NAME",
                               ewmh_atom(c, "UTF8_STRING"), "FVWM3"))
        bits |= 2;
    static const char *const selected[] = {
        "_NET_SUPPORTED", "_NET_SUPPORTING_WM_CHECK", "_NET_CLIENT_LIST",
        "_NET_CLIENT_LIST_STACKING", "_NET_ACTIVE_WINDOW"};
    uint32_t supported[128];
    unsigned n = ewmh_values(c, root, "_NET_SUPPORTED", XCB_ATOM_ATOM,
                              supported, 128), found = 0;
    for (unsigned i = 0; i < sizeof selected / sizeof *selected; ++i) {
        xcb_atom_t a = ewmh_atom(c, selected[i]);
        for (unsigned j = 0; a && j < n; ++j)
            if (supported[j] == a) {
                ++found;
                break;
            }
    }
    if (found == sizeof selected / sizeof *selected)
        bits |= 4;
    int pair = ewmh_values(c, root, "_NET_CLIENT_LIST", XCB_ATOM_WINDOW,
                           clients, 2) == 2 && clients[0] && clients[1] &&
               clients[0] != clients[1] && clients[0] != root &&
               clients[1] != root && (clients[0] == self || clients[1] == self);
    if (pair) {
        unsigned names = 0;
        for (unsigned i = 0; i < 2; ++i) {
            if (ewmh_text(c, clients[i], "WM_NAME", XCB_ATOM_STRING,
                          "Aether Terminal"))
                names |= 1;
            if (ewmh_text(c, clients[i], "WM_NAME", XCB_ATOM_STRING,
                          "Aether Terminal 2"))
                names |= 2;
        }
        if (names == 3)
            bits |= 8;
    }
    if (pair && ewmh_values(c, root, "_NET_CLIENT_LIST_STACKING",
                            XCB_ATOM_WINDOW, stacking, 2) == 2 &&
        ((stacking[0] == clients[0] && stacking[1] == clients[1]) ||
         (stacking[0] == clients[1] && stacking[1] == clients[0])) &&
        ewmh_stacking(c, root, stacking))
        bits |= 16;
    xcb_get_input_focus_reply_t *focus = xcb_get_input_focus_reply(
        c, xcb_get_input_focus(c), NULL);
    if (focus && focus->focus == self &&
        ewmh_values(c, root, "_NET_ACTIVE_WINDOW", XCB_ATOM_WINDOW,
                    &active, 1) == 1 && active == self)
        bits |= 32;
    free(focus);
    return bits;
}
#ifdef AETHER_EWMH_GEOMETRY
/* Fixture limits are sixteen desktops, no struts and a page-aligned virtual
 * canvas. QueryTree/TranslateCoordinates supply the frame oracle. */
static unsigned ewmh_geometry(xcb_connection_t *c, xcb_window_t root,
                              xcb_window_t self)
{
    uint32_t count = 0, current = 0, geometry[2], viewport[32], work[64];
    unsigned bits = 0;
    int desks = ewmh_values(c, root, "_NET_NUMBER_OF_DESKTOPS", XCB_ATOM_CARDINAL,
                            &count, 1) == 1 && count && count <= 16 &&
                ewmh_values(c, root, "_NET_CURRENT_DESKTOP", XCB_ATOM_CARDINAL,
                            &current, 1) == 1 && current < count;
    if (desks)
        bits |= 1u << 6;
    xcb_get_geometry_reply_t *screen = xcb_get_geometry_reply(
        c, xcb_get_geometry(c, root), NULL);
    int canvas = screen && screen->root == root && screen->width &&
                 screen->height && !screen->border_width;
    if (canvas && desks &&
        ewmh_values(c, root, "_NET_DESKTOP_GEOMETRY", XCB_ATOM_CARDINAL,
                    geometry, 2) == 2 &&
        geometry[0] >= screen->width && geometry[1] >= screen->height &&
        geometry[0] % screen->width == 0 && geometry[1] % screen->height == 0 &&
        ewmh_values(c, root, "_NET_DESKTOP_VIEWPORT", XCB_ATOM_CARDINAL,
                    viewport, 32) == count * 2) {
        unsigned valid = 1;
        for (unsigned i = 0; i < count; ++i)
            if (viewport[i * 2] > geometry[0] - screen->width ||
                viewport[i * 2 + 1] > geometry[1] - screen->height)
                valid = 0;
        if (valid)
            bits |= 1u << 7;
    }
    if (canvas && desks &&
        ewmh_values(c, root, "_NET_WORKAREA", XCB_ATOM_CARDINAL,
                    work, 64) == count * 4) {
        unsigned valid = 1;
        for (unsigned i = 0; i < count; ++i)
            if (work[i * 4] || work[i * 4 + 1] ||
                work[i * 4 + 2] != screen->width ||
                work[i * 4 + 3] != screen->height)
                valid = 0;
        if (valid)
            bits |= 1u << 8;
    }
    free(screen);
    uint32_t extent[4];
    xcb_window_t frame = ewmh_frame(c, root, self);
    if (!frame || frame == self ||
        ewmh_values(c, self, "_NET_FRAME_EXTENTS", XCB_ATOM_CARDINAL,
                    extent, 4) != 4)
        return bits;
    xcb_get_geometry_reply_t *fg = xcb_get_geometry_reply(
        c, xcb_get_geometry(c, frame), NULL);
    xcb_get_geometry_reply_t *cg = xcb_get_geometry_reply(
        c, xcb_get_geometry(c, self), NULL);
    xcb_translate_coordinates_reply_t *local = xcb_translate_coordinates_reply(
        c, xcb_translate_coordinates(c, self, frame, 0, 0), NULL);
    xcb_translate_coordinates_reply_t *global = xcb_translate_coordinates_reply(
        c, xcb_translate_coordinates(c, self, root, 0, 0), NULL);
    if (fg && cg && local && global && fg->root == root && cg->root == root &&
        !fg->border_width && !cg->border_width && local->same_screen &&
        global->same_screen && local->dst_x >= 0 && local->dst_y >= 0 &&
        (unsigned)local->dst_x + cg->width <= fg->width &&
        (unsigned)local->dst_y + cg->height <= fg->height &&
        global->dst_x == (int)fg->x + local->dst_x &&
        global->dst_y == (int)fg->y + local->dst_y &&
        extent[0] == (unsigned)local->dst_x &&
        extent[1] == fg->width - (unsigned)local->dst_x - cg->width &&
        extent[2] == (unsigned)local->dst_y &&
        extent[3] == fg->height - (unsigned)local->dst_y - cg->height)
        bits |= 1u << 9;
    free(fg);
    free(cg);
    free(local);
    free(global);
    return bits;
}
#endif
#endif
