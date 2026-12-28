/* SPDX-License-Identifier: BSD-2-Clause */
/* Scripted XCB replies. No server, terminal or X authority is needed. */
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>
#include "terminal-ewmh.h"
#ifdef AETHER_EWMH_RESTART
#include "terminal-restart.h"
#endif

enum { ROOT = 10, WM, FIRST, SECOND, FRAME_A, FRAME_B };
enum { CHECK = 101, NAME, UTF8, SUPPORTED, LIST, STACK, ACTIVE, COUNT, CURRENT, GEOMETRY, VIEWPORT, WORKAREA, EXTENTS, MAP_ORDER };
static const char *const names[] = {
    "_NET_SUPPORTING_WM_CHECK", "_NET_WM_NAME", "UTF8_STRING",
    "_NET_SUPPORTED", "_NET_CLIENT_LIST", "_NET_CLIENT_LIST_STACKING",
    "_NET_ACTIVE_WINDOW", "_NET_NUMBER_OF_DESKTOPS", "_NET_CURRENT_DESKTOP",
    "_NET_DESKTOP_GEOMETRY", "_NET_DESKTOP_VIEWPORT", "_NET_WORKAREA",
    "_NET_FRAME_EXTENTS", "_AETHER_RESTART_MAP_ORDER"
};
enum fault { OK, SELF_LINK, WRONG_NAME, ABSENT, DUPLICATE, REVERSED, FOCUS,
             TRUNCATED, WRONG_FORMAT, BAD_PARENT, WRONG_TYPE, SHORT_REPLY, NO_REPLY };
static enum fault fault;
#ifdef AETHER_EWMH_ACTIVATION
enum activation_fault { ACT_OK, TIMED_IGNORED, STALE_ACCEPTED, STALE_LATE,
                        PAGER_IGNORED, ZERO_OTHER_IGNORED, ZERO_SELF_IGNORED,
                        PUBLICATION_ONLY, FOCUS_ONLY, POLL_FAILED, FLUSH_FAILED,
                        BAD_ACTIVE, CONNECTION_FAILED, NO_FOCUS, BAD_TITLE, SEND_FAILED, UNSTABLE };
static enum activation_fault activation_fault;
static unsigned activation_failure;
static unsigned activation_running, offers, ticks, title_replaced;
static xcb_window_t input = SECOND, publication = SECOND, pending;
#endif
#ifdef AETHER_EWMH_GEOMETRY
static unsigned geometry_fault;
#endif

xcb_intern_atom_cookie_t xcb_intern_atom(xcb_connection_t *c, uint8_t only,
                                        uint16_t size, const char *name)
{
    (void)c;
#ifdef AETHER_EWMH_RESTART
    assert(only || (size == 25 && !memcmp(name, "_AETHER_RESTART_MAP_ORDER", 25)));
#else
    assert(only);
#endif
    if (size == 7 && !memcmp(name, "WM_NAME", 7))
        return (xcb_intern_atom_cookie_t){XCB_ATOM_WM_NAME};
    for (unsigned i = 0; i < sizeof names / sizeof names[0]; ++i)
        if (strlen(names[i]) == size && !memcmp(name, names[i], size))
            return (xcb_intern_atom_cookie_t){CHECK + i};
    abort();
}
xcb_intern_atom_reply_t *xcb_intern_atom_reply(xcb_connection_t *c,
    xcb_intern_atom_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    xcb_intern_atom_reply_t *r = calloc(1, sizeof *r);
    r->atom = cookie.sequence;
    return r;
}

xcb_get_property_cookie_t xcb_get_property(xcb_connection_t *c, uint8_t del,
    xcb_window_t w, xcb_atom_t prop, xcb_atom_t type, uint32_t offset, uint32_t length)
{
    (void)c;
    (void)type;
    assert(!del && !offset && length && length <= 1024);
    return (xcb_get_property_cookie_t){w * 256 + prop};
}
xcb_get_property_reply_t *xcb_get_property_reply(xcb_connection_t *c,
    xcb_get_property_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    unsigned w = cookie.sequence / 256, prop = cookie.sequence % 256;
    if (fault == NO_REPLY)
        return NULL;
    xcb_get_property_reply_t *r = calloc(1, sizeof *r + 32);
    uint32_t *words = (void *)(r + 1);
    r->type = XCB_ATOM_WINDOW;
    r->format = 32;
    r->value_len = 1;
    switch (prop) {
    case CHECK:
        words[0] = fault == SELF_LINK && w == WM ? ROOT : WM;
        break;
    case NAME:
        assert(w == WM);
        r->type = UTF8;
        r->format = 8;
        r->value_len = 5;
        memcpy(words, fault == WRONG_NAME ? "FVWM2" : "FVWM3", 5);
        break;
    case SUPPORTED:
        r->type = XCB_ATOM_ATOM;
        r->value_len = fault == ABSENT ? 4 : 5;
        memcpy(words, (uint32_t[]){SUPPORTED, LIST, STACK, CHECK, ACTIVE}, 20);
        break;
    case MAP_ORDER:
    case LIST:
    case STACK:
        r->value_len = 2;
        words[0] = FIRST;
        words[1] = SECOND;
        if (prop == LIST) {
            if (fault == DUPLICATE)
                words[0] = SECOND;
            if (fault == TRUNCATED)
                r->bytes_after = 4;
            if (fault == WRONG_FORMAT)
                r->format = 8;
            if (fault == WRONG_TYPE)
                r->type = XCB_ATOM_CARDINAL;
#ifdef AETHER_EWMH_RESTART
        } else if ((prop == STACK && fault != REVERSED) ||
                   (prop == MAP_ORDER && fault == REVERSED)) {
#else
        } else if (fault == REVERSED) {
#endif
            words[0] = SECOND;
            words[1] = FIRST;
        }
        break;
    case ACTIVE:
        words[0] = SECOND;
#ifdef AETHER_EWMH_RESTART
        words[0] = fault == FOCUS ? SECOND : FIRST;
#endif
#ifdef AETHER_EWMH_ACTIVATION
        if (activation_running) {
            words[0] = publication;
            if (offers && activation_fault == BAD_ACTIVE)
                r->type = XCB_ATOM_CARDINAL;
        }
#endif
        break;
#ifdef AETHER_EWMH_GEOMETRY
    case COUNT:
        r->type = XCB_ATOM_CARDINAL;
        words[0] = geometry_fault == 1 ? 17 : 2;
        break;
    case CURRENT:
        r->type = XCB_ATOM_CARDINAL;
        words[0] = 1;
        break;
    case GEOMETRY:
        r->type = XCB_ATOM_CARDINAL;
        r->value_len = 2;
        words[0] = geometry_fault == 2 ? 319 : 960;
        words[1] = 720;
        break;
    case VIEWPORT:
        r->type = XCB_ATOM_CARDINAL;
        r->value_len = geometry_fault == 3 ? 3 : 4;
        words[0] = geometry_fault == 4 ? 961 : 0;
        break;
    case WORKAREA:
        r->type = XCB_ATOM_CARDINAL;
        r->value_len = 8;
        words[2] = words[6] = geometry_fault == 5 ? 321 : 320;
        words[3] = words[7] = 240;
        break;
    case EXTENTS:
        r->type = XCB_ATOM_CARDINAL;
        r->value_len = 4;
        memcpy(words, (uint32_t[]){4,4,32,4}, 16);
        if (geometry_fault == 6)
            words[1] = 5;
        break;
#endif
    case XCB_ATOM_WM_NAME: {
        const char *title = w == FIRST ? "Aether Terminal" : "Aether Terminal 2";
        r->type = XCB_ATOM_STRING;
        r->format = 8;
        r->value_len = strlen(title);
#ifdef AETHER_EWMH_ACTIVATION
        if (activation_running && activation_fault == BAD_TITLE)
            title = "Unknown Terminal ";
#endif
        memcpy(words, title, r->value_len);
        break;
    }
    default:
        abort();
    }
    r->length = (r->value_len * (r->format / 8) + 3) / 4;
    if (prop == LIST && fault == SHORT_REPLY)
        r->length = 1;
    return r;
}

xcb_query_tree_cookie_t xcb_query_tree(xcb_connection_t *c, xcb_window_t w)
{
    (void)c;
    return (xcb_query_tree_cookie_t){w};
}
xcb_query_tree_reply_t *xcb_query_tree_reply(xcb_connection_t *c,
    xcb_query_tree_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    xcb_query_tree_reply_t *r = calloc(1, sizeof *r + 12);
    r->root = ROOT;
    switch (cookie.sequence) {
    case ROOT:
        r->length = r->children_len = 3;
#ifdef AETHER_EWMH_RESTART
        memcpy(r + 1, (uint32_t[]){FRAME_B, WM, FRAME_A}, 12);
#else
        memcpy(r + 1, (uint32_t[]){FRAME_A, WM, FRAME_B}, 12);
#endif
        break;
    case FIRST:
        r->parent = FRAME_A;
        break;
    case SECOND:
        r->parent = fault == BAD_PARENT ? SECOND : FRAME_B;
        break;
    default:
        r->parent = ROOT;
    }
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
#ifdef AETHER_EWMH_ACTIVATION
    if (activation_running && offers && activation_fault == NO_FOCUS)
        return NULL;
#endif
    xcb_get_input_focus_reply_t *r = calloc(1, sizeof *r);
    r->focus = fault == FOCUS ? FIRST : SECOND;
#ifdef AETHER_EWMH_RESTART
    r->focus = fault == FOCUS ? SECOND : FIRST;
#endif
#ifdef AETHER_EWMH_ACTIVATION
    if (activation_running)
        r->focus = input;
#endif
    return r;
}
#ifdef AETHER_EWMH_GEOMETRY
xcb_get_geometry_cookie_t xcb_get_geometry(xcb_connection_t *c, xcb_drawable_t w)
{
    (void)c;
    return (xcb_get_geometry_cookie_t){w};
}
xcb_get_geometry_reply_t *xcb_get_geometry_reply(xcb_connection_t *c,
    xcb_get_geometry_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    if (geometry_fault == 7)
        return NULL;
    xcb_get_geometry_reply_t *r = calloc(1, sizeof *r);
    r->root = ROOT;
    if (cookie.sequence == ROOT) {
        r->width = 320;
        r->height = 240;
    } else if (cookie.sequence == FRAME_B) {
        r->x = 20;
        r->y = 40;
        r->width = 268;
        r->height = 196;
    } else {
        assert(cookie.sequence == SECOND);
        r->width = 260;
        r->height = 160;
    }
    return r;
}
xcb_translate_coordinates_cookie_t xcb_translate_coordinates(xcb_connection_t *c,
    xcb_window_t src, xcb_window_t dst, int16_t x, int16_t y)
{
    (void)c;
    assert(src == SECOND && !x && !y);
    return (xcb_translate_coordinates_cookie_t){dst};
}
xcb_translate_coordinates_reply_t *xcb_translate_coordinates_reply(xcb_connection_t *c,
    xcb_translate_coordinates_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)error;
    xcb_translate_coordinates_reply_t *r = calloc(1, sizeof *r);
    r->same_screen = geometry_fault != 8;
    r->dst_x = cookie.sequence == ROOT ? 24 : 4;
    r->dst_y = cookie.sequence == ROOT ? 72 : 32;
    if (geometry_fault == 9 && cookie.sequence == ROOT)
        ++r->dst_x;
    return r;
}
#endif

#ifdef AETHER_EWMH_ACTIVATION
xcb_void_cookie_t xcb_change_property(xcb_connection_t *c, uint8_t mode,
    xcb_window_t w, xcb_atom_t property, xcb_atom_t type, uint8_t format,
    uint32_t length, const void *data)
{
    (void)c;
    assert(activation_running && mode == XCB_PROP_MODE_REPLACE && w == SECOND);
    assert(property == XCB_ATOM_WM_NAME && type == XCB_ATOM_STRING);
    assert(format == 8 && length == 17 &&
           !memcmp(data, "Aether Terminal 2", length));
    title_replaced = 1;
    return (xcb_void_cookie_t){1};
}

xcb_void_cookie_t xcb_send_event_checked(xcb_connection_t *c, uint8_t propagate,
    xcb_window_t destination, uint32_t mask, const char *data)
{
    (void)c;
    const xcb_client_message_event_t *e = (const void *)data;
    assert(activation_running && title_replaced && !propagate);
    assert(destination == ROOT && mask == (XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT |
                                           XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY));
    assert(e->response_type == XCB_CLIENT_MESSAGE && e->format == 32 &&
           e->type == ACTIVE);
    ++offers;
    ticks = 0;
    assert(offers <= 5);
    xcb_window_t targets[] = {FIRST, SECOND, SECOND, FIRST, SECOND};
    xcb_window_t previous[] = {SECOND, FIRST, FIRST, SECOND, FIRST};
    uint32_t times[] = {100, 99, 99, 0, 0};
    assert(e->window == targets[offers - 1] &&
           e->data.data32[0] == (offers == 3 ? 2u : 1u) &&
           e->data.data32[1] == times[offers - 1] &&
           e->data.data32[2] == previous[offers - 1] &&
           !e->data.data32[3] && !e->data.data32[4]);
    int ignored = (offers == 1 && activation_fault == TIMED_IGNORED) ||
        (offers == 3 && activation_fault == PAGER_IGNORED) ||
        (offers == 4 && activation_fault == ZERO_OTHER_IGNORED) ||
        (offers == 5 && activation_fault == ZERO_SELF_IGNORED) ||
        (offers == 2 && activation_fault != STALE_ACCEPTED &&
         activation_fault != STALE_LATE);
    pending = ignored ? XCB_NONE : e->window;
    return (xcb_void_cookie_t){1};
}

xcb_generic_error_t *xcb_request_check(xcb_connection_t *c,
                                        xcb_void_cookie_t cookie)
{
    (void)c;
    assert(cookie.sequence == 1);
    return activation_fault == SEND_FAILED ? calloc(1, sizeof(xcb_generic_error_t)) : NULL;
}

int xcb_flush(xcb_connection_t *c)
{
    (void)c;
    return activation_fault != FLUSH_FAILED;
}

int xcb_connection_has_error(xcb_connection_t *c)
{
    (void)c;
    return activation_fault == CONNECTION_FAILED;
}

int poll(struct pollfd *fds, nfds_t count, int timeout)
{
    assert(!fds && !count && timeout == 10 && activation_running && offers);
    if (activation_fault == POLL_FAILED)
        return -1;
    ++ticks;
    unsigned delay = offers == 2 && activation_fault == STALE_LATE ? 16 : 4;
    if (ticks == delay && pending) {
        if (activation_fault != PUBLICATION_ONLY)
            input = pending;
        if (activation_fault != FOCUS_ONLY)
            publication = pending;
        pending = XCB_NONE;
    }
    if (offers == 1 && ticks >= 4 && activation_fault == UNSTABLE) {
        input = publication = ticks % 3 == 1 ? FIRST : SECOND;
    }
    return 0;
}

static unsigned activation_case(enum activation_fault problem)
{
    activation_fault = problem;
    offers = ticks = title_replaced = 0;
    input = publication = SECOND;
    pending = XCB_NONE;
    return ewmh_activation(NULL, ROOT, SECOND, 100, &activation_failure);
}
#endif

#ifdef AETHER_EWMH_RESTART
#define main ewmh_base_tests
#endif
int main(void)
{
    assert(ewmh_snapshot(NULL, ROOT, SECOND) == 63);
    unsigned bits[] = {0, 1, 2, 4, 8, 16, 32, 8, 8, 16, 8, 8, 1};
    for (fault = SELF_LINK; fault <= NO_REPLY; ++fault)
        assert(!(ewmh_snapshot(NULL, ROOT, SECOND) & bits[fault]));
#ifdef AETHER_EWMH_GEOMETRY
    fault = OK;
    assert(ewmh_geometry(NULL, ROOT, SECOND) == 960);
    unsigned geometry_bits[] = {0,64,128,128,128,256,512,128,512,512};
    for (geometry_fault = 1; geometry_fault <= 9; ++geometry_fault)
        assert(!(ewmh_geometry(NULL, ROOT, SECOND) & geometry_bits[geometry_fault]));
#endif
#ifdef AETHER_EWMH_ACTIVATION
    geometry_fault = 0;
    activation_running = 1;
    assert(activation_case(ACT_OK) == 31744 && offers == 5);
    assert(input == SECOND && publication == SECOND && !activation_failure);
    assert(activation_case(TIMED_IGNORED) == 0 && ticks == 64);
    assert(activation_failure == EWMH_CONVERGENCE);
    assert(activation_case(STALE_ACCEPTED) == 1024);
    assert(activation_failure == EWMH_STALE);
    assert(activation_case(STALE_LATE) == 1024 && ticks == 16);
    assert(activation_failure == EWMH_STALE);
    assert(activation_case(PAGER_IGNORED) == 3072 && ticks == 64);
    assert(activation_failure == EWMH_CONVERGENCE);
    assert(activation_case(ZERO_OTHER_IGNORED) == 7168 && ticks == 64);
    assert(activation_failure == EWMH_CONVERGENCE);
    assert(activation_case(ZERO_SELF_IGNORED) == 15360 && ticks == 64);
    assert(activation_failure == EWMH_CONVERGENCE);
    assert(activation_case(PUBLICATION_ONLY) == 0);
    assert(activation_failure == EWMH_FOCUS);
    assert(activation_case(FOCUS_ONLY) == 0);
    assert(activation_failure == EWMH_PUBLICATION);
    assert(activation_case(POLL_FAILED) == 0);
    assert(activation_failure == EWMH_TRANSPORT);
    assert(activation_case(FLUSH_FAILED) == 0);
    assert(activation_failure == EWMH_TRANSPORT);
    assert(activation_case(BAD_ACTIVE) == 0);
    assert(activation_failure == EWMH_PUBLICATION);
    assert(activation_case(CONNECTION_FAILED) == 0);
    assert(activation_failure == EWMH_TRANSPORT);
    assert(activation_case(NO_FOCUS) == 0);
    assert(activation_failure == EWMH_TRANSPORT);
    assert(activation_case(BAD_TITLE) == 0 && !title_replaced && !offers);
    assert(activation_failure == EWMH_PRECONDITION);
    assert(activation_case(SEND_FAILED) == 0 && activation_failure == EWMH_SEND);
    assert(activation_case(UNSTABLE) == 0 && activation_failure == EWMH_CONVERGENCE);
    assert(ewmh_activation(NULL, ROOT, SECOND, 0, &activation_failure) == 0);
    assert(activation_failure == EWMH_PRECONDITION);
    assert(ewmh_activation(NULL, ROOT, SECOND, 1, &activation_failure) == 0);
    assert(ewmh_activation(NULL, ROOT, ROOT, 100, &activation_failure) == 0);
    activation_fault = ACT_OK;
    input = publication = SECOND;
    xcb_key_press_event_t key = {
        .response_type = XCB_KEY_PRESS, .event = SECOND, .root = ROOT,
        .same_screen = 1};
    assert(ewmh_key_guard(&key, ROOT, SECOND) == EWMH_OK);
    key.response_type |= 128;
    assert(ewmh_key_guard(&key, ROOT, SECOND) == EWMH_KEY);
    key.response_type = XCB_KEY_PRESS;
    key.event = FIRST;
    assert(ewmh_key_guard(&key, ROOT, SECOND) == EWMH_KEY);
    key.event = SECOND;
    key.root = WM;
    assert(ewmh_key_guard(&key, ROOT, SECOND) == EWMH_KEY);
    key.root = ROOT;
    key.same_screen = 0;
    assert(ewmh_key_guard(&key, ROOT, SECOND) == EWMH_KEY);
    fault = DUPLICATE;
    assert(ewmh_activation(NULL, ROOT, SECOND, 100, &activation_failure) == 0);
#endif
    return 0;
}

#ifdef AETHER_EWMH_RESTART
#undef main
static unsigned request_step, watch_failed, hidden;
xcb_void_cookie_t xcb_grab_server(xcb_connection_t *c)
{
    (void)c;
    assert(request_step++ == 0);
    return (xcb_void_cookie_t){1};
}
xcb_void_cookie_t xcb_change_property(xcb_connection_t *c, uint8_t mode,
    xcb_window_t w, xcb_atom_t property, xcb_atom_t type, uint8_t format,
    uint32_t length, const void *data)
{
    (void)c;
    assert(request_step++ == 1 && mode == XCB_PROP_MODE_APPEND && w == ROOT);
    assert(property == MAP_ORDER && type == XCB_ATOM_WINDOW && format == 32 &&
           length == 1 && *(const uint32_t *)data == FIRST);
    return (xcb_void_cookie_t){1};
}
xcb_void_cookie_t xcb_map_window(xcb_connection_t *c, xcb_window_t w)
{
    (void)c;
    assert(request_step++ == 2 && w == FIRST);
    return (xcb_void_cookie_t){1};
}
xcb_void_cookie_t xcb_ungrab_server(xcb_connection_t *c)
{
    (void)c;
    assert(request_step++ == 3);
    return (xcb_void_cookie_t){1};
}
xcb_void_cookie_t xcb_change_window_attributes_checked(xcb_connection_t *c,
    xcb_window_t w, uint32_t mask, const void *data)
{
    (void)c;
    assert(w == WM && mask == XCB_CW_EVENT_MASK &&
           *(const uint32_t *)data == XCB_EVENT_MASK_STRUCTURE_NOTIFY);
    return (xcb_void_cookie_t){1};
}
xcb_generic_error_t *xcb_request_check(xcb_connection_t *c, xcb_void_cookie_t cookie)
{
    (void)c;
    assert(cookie.sequence == 1);
    return watch_failed ? calloc(1, sizeof(xcb_generic_error_t)) : NULL;
}
xcb_get_window_attributes_cookie_t xcb_get_window_attributes(xcb_connection_t *c,
    xcb_window_t w)
{
    (void)c;
    assert(w == FIRST || w == SECOND);
    return (xcb_get_window_attributes_cookie_t){w};
}
xcb_get_window_attributes_reply_t *xcb_get_window_attributes_reply(xcb_connection_t *c,
    xcb_get_window_attributes_cookie_t cookie, xcb_generic_error_t **error)
{
    (void)c;
    (void)cookie;
    (void)error;
    xcb_get_window_attributes_reply_t *r = calloc(1, sizeof *r);
    r->map_state = hidden ? XCB_MAP_STATE_UNMAPPED : XCB_MAP_STATE_VIEWABLE;
    return r;
}
static xcb_key_press_event_t restart_key = {
    .response_type = XCB_KEY_PRESS, .root = ROOT,
    .event = FIRST, .same_screen = 1};
static void restart_reset(void)
{
    memset(&restart_observer, 0, sizeof restart_observer);
    fault = OK;
    watch_failed = hidden = 0;
}
static uint32_t decode_xid(unsigned phase, unsigned index)
{
    uint32_t high = restart_color(phase, index * 2);
    uint32_t low = restart_color(phase, index * 2 + 1);
    unsigned channel = low & 255;
    assert(low == channel * 0x010101u);
    return (high << 8) | channel;
}
static void captured(unsigned phase)
{
    const uint32_t expected[] = {FIRST, SECOND, FIRST, SECOND, SECOND, FIRST};
    for (unsigned i = 0; i < 6; ++i)
        assert(decode_xid(phase, i) == expected[i]);
    assert(restart_color(phase, 12) == 0x020202);
}
static void destroyed(void)
{
    xcb_destroy_notify_event_t event = {
        .response_type = XCB_DESTROY_NOTIFY, .event = WM, .window = WM};
    assert(restart_destroy(&event));
}
int main(void)
{
    for (unsigned bits = 0; bits < 256; ++bits) {
        unsigned char row[8];
        for (unsigned x = 0; x < 8; ++x)
            row[x] = (bits >> x) & 1;
        unsigned cleared = 0, painted = 0;
        for (unsigned x = 0; x < 8; ++x) {
            if (!row[x])
                continue;
            unsigned run = dirty_run(row + x, 8 - x);
            assert(run && x + run <= 8);
            cleared |= ((1u << run) - 1) << x;
            x += run - 1;
        }
        for (unsigned x = 0; x < 5; ++x) {
            if (!(bits & (16u >> x)))
                continue;
            unsigned run = ink_run(bits, x);
            assert(run && x + run <= 5);
            painted |= ((1u << run) - 1) << (5 - x - run);
            x += run - 1;
        }
        assert(cleared == bits && painted == (bits & 31));
    }
    xcb_map_notify_event_t map = {
        .response_type = XCB_MAP_NOTIFY, .event = FIRST, .window = FIRST};
    assert(restart_initial_map(&map, FIRST, 0));
    assert(!restart_initial_map(&map, FIRST, 1));
    assert(!restart_initial_map(&map, SECOND, 0));
    map.response_type |= 128;
    assert(!restart_initial_map(&map, FIRST, 0));
    restart_reset();
    restart_focus(NULL, FIRST);
    assert(restart_focus_color() == 0x36ce71);
    restart_observer.destroyed = 1;
    assert(restart_focus_color() == 0x63b7bb);
    fault = FOCUS;
    restart_focus(NULL, FIRST);
    assert(restart_focus_color() == 0xe03576);
    restart_reset();
    assert(restart_map(NULL, ROOT, FIRST) && request_step == 4);
    restart_reset();
    assert(restart_color(0, 0) == 0 && restart_color(1, 0) == 0);
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) == 255);
    captured(0);
    assert(restart_color(1, 0) == 0);
    destroyed();
    /* The successor deliberately reuses WM's numeric XID. Destruction is
     * still independently required and the new live self-reference checked. */
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) == 65535);
    assert(restart_observer.phase == 2);
    captured(0);
    captured(1);
    restart_observer.captured[1][0] = 0xfedcba98;
    assert(decode_xid(1, 0) == 0xfedcba98);
    assert(decode_xid(0, 0) == FIRST);
    for (enum fault bad = SELF_LINK; bad <= NO_REPLY; ++bad) {
        restart_reset();
        assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) == 255);
        destroyed();
        fault = bad;
        assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) != 65535);
    }
    restart_reset();
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) == 255);
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) != 65535);
    restart_reset();
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) == 255);
    destroyed();
    destroyed();
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) != 65535);
    restart_reset();
    fault = DUPLICATE;
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) != 255);
    assert(decode_xid(0, 0) == FIRST && decode_xid(0, 2) == SECOND);
    restart_reset();
    fault = TRUNCATED;
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) != 255);
    assert(restart_color(0, 12) == 0x020002);
    restart_reset();
    hidden = 1;
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) != 255);
    restart_reset();
    watch_failed = 1;
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) != 255);
    restart_reset();
    restart_key.response_type |= 128;
    assert(restart_snapshot(NULL, ROOT, FIRST, &restart_key) != 255);
    restart_key.response_type = XCB_KEY_PRESS;
    restart_reset();
    assert(restart_snapshot(NULL, ROOT, SECOND, &restart_key) != 255);
    return 0;
}
#endif
