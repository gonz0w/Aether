/* SPDX-License-Identifier: BSD-2-Clause */
#include <poll.h>
#include <stdint.h>
#include <sys/socket.h>
#include <sys/un.h>
#include "terminal-state.h"
#include "terminal-font.h"
#include <errno.h>
#include <stdlib.h>
#include <xcb/xcb.h>
#ifdef AETHER_EWMH_DIAGNOSTIC
#include "terminal-ewmh.h"
#ifdef AETHER_EWMH_DESKTOPS
#include "terminal-desktops.h"
static struct desktops_result diagnostic_desktops;
#elif defined(AETHER_EWMH_WORKAREAS)
#include "terminal-workareas.h"
static struct workareas_result diagnostic_workareas;
#elif defined(AETHER_EWMH_FULLSCREEN)
#include "terminal-fullscreen.h"
static struct fullscreen_result diagnostic_fullscreen;
#elif defined(AETHER_EWMH_LIFECYCLE)
#include "terminal-lifecycle.h"
static struct lifecycle_result diagnostic_lifecycle;
#endif
#ifdef AETHER_EWMH_RESTART
#include "terminal-restart.h"
#endif
static unsigned diagnostic_seen, diagnostic_bits;
#endif

static struct terminal terminal;
int aether_runtime_init(void);
static long master(unsigned key, unsigned size, unsigned long *bytes,
                   unsigned long *accepted)
{
    register unsigned long op __asm__("rax") = 0x2801a;
    register unsigned long cap __asm__("rdi") = 0xf201;
    register unsigned long input __asm__("rsi") = key;
    register unsigned long data __asm__("rdx") = size;
    register unsigned long ack __asm__("r8") = 0;
    __asm__ __volatile__("int $0x81"
                         : "+a"(op), "+D"(cap), "+S"(input), "+d"(data),
                           "+r"(ack)
                         :
                         : "rcx", "r11", "memory");
    *bytes = data;
    *accepted = ack;
    return (long)op;
}
static void rectangles(xcb_connection_t *c, xcb_window_t w, xcb_gcontext_t gc,
                       uint32_t color, xcb_rectangle_t *r, unsigned n)
{
    if (!n)
        return;
    xcb_change_gc(c, gc, XCB_GC_FOREGROUND, &color);
    xcb_poly_fill_rectangle(c, w, gc, n, r);
}
static void draw(xcb_connection_t *c, xcb_window_t w, xcb_gcontext_t gc)
{
    xcb_rectangle_t rect[128];
    unsigned n = 0;
    for (unsigned y = 0; y < terminal.rows; ++y)
        for (unsigned x = 0; x < terminal.cols; ++x)
            if (terminal.dirty[y][x]) {
                unsigned run = 1;
#ifdef AETHER_EWMH_RESTART
                run = dirty_run(&terminal.dirty[y][x], terminal.cols - x);
#endif
                rect[n++] = (xcb_rectangle_t){x * 6 + 2, y * 9 + 2, 6 * run, 9};
                x += run - 1;
                if (n == 128) {
                    rectangles(c, w, gc, 0x211e19, rect, n);
                    n = 0;
                }
            }
    rectangles(c, w, gc, 0x211e19, rect, n);
    n = 0;
    for (unsigned y = 0; y < terminal.rows; ++y)
        for (unsigned x = 0; x < terminal.cols; ++x) {
            if (!terminal.dirty[y][x])
                continue;
            terminal.dirty[y][x] = 0;
            unsigned b = terminal.cells[y][x];
            if (b < 32 || b > 126)
                b = '?';
            for (unsigned gy = 0; gy < 7; ++gy)
                for (unsigned gx = 0; gx < 5; ++gx) {
                    if (!(terminal_font[b - 32][gy] & (16 >> gx)))
                        continue;
                    unsigned run = 1;
#ifdef AETHER_EWMH_RESTART
                    run = ink_run(terminal_font[b - 32][gy], gx);
#endif
                    rect[n++] =
                        (xcb_rectangle_t){x * 6 + gx + 2, y * 9 + gy + 2, run, 1};
                    gx += run - 1;
                    if (n == 128) {
                        rectangles(c, w, gc, 0xe5dfd3, rect, n);
                        n = 0;
                    }
                }
        }
    rectangles(c, w, gc, 0xe5dfd3, rect, n);
    rect[0] = (xcb_rectangle_t){terminal.x * 6 + 2, terminal.y * 9 + 9, 5, 1};
    rectangles(c, w, gc, 0xd9bf73, rect, 1);
#ifdef AETHER_EWMH_DIAGNOSTIC
#ifdef AETHER_EWMH_RESTART
    const unsigned swatches = 18;
#elif defined(AETHER_EWMH_DESKTOPS) || defined(AETHER_EWMH_WORKAREAS) || defined(AETHER_EWMH_FULLSCREEN) || defined(AETHER_EWMH_LIFECYCLE)
    const unsigned swatches = 19;
#elif defined(AETHER_EWMH_ACTIVATION)
    const unsigned swatches = 20;
#elif defined(AETHER_EWMH_GEOMETRY)
    const unsigned swatches = 11;
#else
    const unsigned swatches = 7;
#endif
    if (diagnostic_seen)
        for (unsigned i = 0; i < swatches; ++i) {
            rect[0] = (xcb_rectangle_t){4 + 10 * i, 130, 8, 8};
            uint32_t color = i == 0 ? 0x9546ef :
                diagnostic_bits & (1u << (i - 1)) ? 0x36ce71 : 0xe03576;
#ifdef AETHER_EWMH_DESKTOPS
            if (i == 18)
                color = diagnostic_desktops.complete ? 0x63b7bb : 0xd9bf73;
#elif defined(AETHER_EWMH_WORKAREAS)
            if (i == 18)
                color = diagnostic_workareas.complete ? 0x66b8d0 : 0xd9bf73;
#elif defined(AETHER_EWMH_FULLSCREEN)
            if (i == 18)
                color = diagnostic_fullscreen.complete ? 0x69b59e : 0xd9bf73;
#elif defined(AETHER_EWMH_LIFECYCLE)
            if (i == 18)
                color = diagnostic_lifecycle.complete ? 0x57acd4 : 0xd9bf73;
#endif
#ifdef AETHER_EWMH_RESTART
            if (i == 17)
                color = restart_observer.phase == 2 ? 0x36ce71 : 0xd9bf73;
#endif
            rectangles(c, w, gc, color, rect, 1);
        }
#if defined(AETHER_EWMH_DESKTOPS) || defined(AETHER_EWMH_WORKAREAS) || defined(AETHER_EWMH_FULLSCREEN) || defined(AETHER_EWMH_LIFECYCLE)
    if (diagnostic_seen)
        for (unsigned final = 0; final < 2; ++final)
            for (unsigned cell = 0; cell < 6; ++cell) {
                rect[0] = (xcb_rectangle_t){4 + 4 * cell, 142 + 8 * final, 4, 4};
#ifdef AETHER_EWMH_LIFECYCLE
                uint32_t color = lifecycle_color(&diagnostic_lifecycle, final, cell);
#elif defined(AETHER_EWMH_FULLSCREEN)
                uint32_t color = fullscreen_color(&diagnostic_fullscreen, final, cell);
#elif defined(AETHER_EWMH_WORKAREAS)
                uint32_t color = workareas_color(&diagnostic_workareas, final, cell);
#else
                uint32_t color = desktops_color(&diagnostic_desktops, final, cell);
#endif
                rectangles(c, w, gc, color, rect, 1);
            }
#endif
#ifdef AETHER_EWMH_RESTART
    rect[0] = (xcb_rectangle_t){200, 130, 4, 4};
    rectangles(c, w, gc, restart_focus_color(), rect, 1);
    if (diagnostic_seen)
        for (unsigned phase = 0; phase < 2; ++phase)
            for (unsigned cell = 0; cell < 13; ++cell) {
                rect[0] = (xcb_rectangle_t){4 + 4 * cell, 142 + 8 * phase, 4, 4};
                rectangles(c, w, gc, restart_color(phase, cell), rect, 1);
            }
#endif
#endif
}
static xcb_atom_t atom(xcb_connection_t *c, const char *name)
{
    xcb_intern_atom_reply_t *reply = xcb_intern_atom_reply(
        c, xcb_intern_atom(c, 0, strlen(name), name), NULL);
    if (!reply)
        return XCB_NONE;
    xcb_atom_t result = reply->atom;
    free(reply);
    return result;
}
int main(int argc, char **argv)
{
    if (argc != 1 || !argv || !argv[0] ||
        (strcmp(argv[0], "aether-terminal") &&
         strcmp(argv[0], "aether-terminal-2")))
        return 123;
    unsigned second = !strcmp(argv[0], "aether-terminal-2");
    if (aether_runtime_init())
        return 112;
    /* The session owner admits a terminal only after X.Org is listening. */
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0);
    if (fd < 0)
        return 111;
    struct sockaddr_un address = {.sun_family = AF_UNIX, .sun_path = "/tmp/X0"};
    if (connect(fd, (struct sockaddr *)&address, sizeof address))
        return 113;
    xcb_connection_t *c = xcb_connect_to_fd(fd, NULL);
    if (!c || xcb_connection_has_error(c))
        return 114;
    xcb_screen_iterator_t roots = xcb_setup_roots_iterator(xcb_get_setup(c));
    if (roots.rem != 1)
        return 115;
    const xcb_screen_t *s = roots.data;
    xcb_window_t w = xcb_generate_id(c);
    uint32_t attrs[] = {0x211e19, XCB_EVENT_MASK_EXPOSURE |
                                      XCB_EVENT_MASK_KEY_PRESS |
                                      XCB_EVENT_MASK_BUTTON_PRESS |
                                      XCB_EVENT_MASK_STRUCTURE_NOTIFY |
                                      XCB_EVENT_MASK_FOCUS_CHANGE};
    xcb_create_window(c, s->root_depth, w, s->root, second ? 28 : 4,
                      second ? 40 : 4, 260, 160, 0,
                      XCB_WINDOW_CLASS_INPUT_OUTPUT, s->root_visual,
                      XCB_CW_BACK_PIXEL | XCB_CW_EVENT_MASK, attrs);
    const char *title = second ? "Aether Terminal 2" : "Aether Terminal";
    xcb_change_property(c, XCB_PROP_MODE_REPLACE, w, XCB_ATOM_WM_NAME,
                        XCB_ATOM_STRING, 8, strlen(title), title);
    xcb_atom_t protocols = atom(c, "WM_PROTOCOLS"),
               close = atom(c, "WM_DELETE_WINDOW"),
               moveresize = atom(c, "_NET_WM_MOVERESIZE");
    if (!protocols || !close || !moveresize)
        return 116;
#ifdef AETHER_EWMH_LIFECYCLE
    xcb_atom_t supported[] = {close, atom(c, "WM_TAKE_FOCUS")};
    if (!supported[1])
        return 116;
    xcb_change_property(c, XCB_PROP_MODE_REPLACE, w, protocols, XCB_ATOM_ATOM,
                        32, 2, supported);
#else
    xcb_change_property(c, XCB_PROP_MODE_REPLACE, w, protocols, XCB_ATOM_ATOM,
                        32, 1, &close);
#endif
    xcb_gcontext_t gc = xcb_generate_id(c);
    xcb_create_gc(c, gc, w, 0, NULL);
#ifdef AETHER_EWMH_RESTART
    if (!restart_map(c, s->root, w))
        return 124;
#else
    xcb_map_window(c, w);
#endif
    xcb_flush(c);
    terminal_size(&terminal, 42, 17);
    unsigned mapped = 0, ready = 0, redraw = 1;
    int status = 0;
    for (;;) {
        /* A busy reader must not block resize, close or the PTY pump. */
        xcb_generic_event_t *event;
#ifdef AETHER_EWMH_RESTART
        int sample_focus = 0, idle = 1;
#endif
        for (unsigned i = 0; i < 32; ++i) {
#ifdef AETHER_EWMH_LIFECYCLE
            event = lifecycle_event(c, &diagnostic_lifecycle);
#else
            event = xcb_poll_for_event(c);
#endif
            if (!event)
                break;
            unsigned type = event->response_type & 127;
#ifdef AETHER_EWMH_RESTART
            idle = 0;
            if (type == XCB_FOCUS_IN || type == XCB_FOCUS_OUT ||
                type == XCB_MAP_NOTIFY || type == XCB_UNMAP_NOTIFY)
                sample_focus = 1;
#endif
            if (!type) {
                status = 117;
                free(event);
                goto done;
            }
            if (type == XCB_EXPOSE) {
                memset(terminal.dirty, 1, sizeof terminal.dirty);
                redraw = 1;
            } else if (type == XCB_CONFIGURE_NOTIFY) {
                redraw = 1;
                xcb_configure_notify_event_t *e = (void *)event;
                terminal_size(&terminal, e->width > 4 ? (e->width - 4) / 6 : 1,
                              e->height > 4 ? (e->height - 4) / 9 : 1);
            } else if (type == XCB_MAP_NOTIFY) {
#ifdef AETHER_EWMH_RESTART
                if (restart_initial_map((xcb_map_notify_event_t *)event, w, mapped))
#elif defined(AETHER_EWMH_DESKTOPS) || defined(AETHER_EWMH_WORKAREAS) || defined(AETHER_EWMH_FULLSCREEN) || defined(AETHER_EWMH_LIFECYCLE)
                if (!mapped && event->response_type == XCB_MAP_NOTIFY &&
                    ((xcb_map_notify_event_t *)event)->window == w &&
                    ((xcb_map_notify_event_t *)event)->event == w)
#endif
                    xcb_set_input_focus(c, XCB_INPUT_FOCUS_POINTER_ROOT, w,
                                        XCB_CURRENT_TIME);
                mapped = 1;
            } else if (event->response_type == XCB_BUTTON_PRESS && ready) {
                xcb_button_press_event_t *e = (void *)event;
                if (e->event == w && e->root == s->root && e->same_screen &&
                    move_gesture(e->detail, e->state)) {
                    /* Release the implicit grab before asking the manager
                     * to track the pointer (EWMH move 8, source application). */
                    xcb_client_message_event_t move = {
                        .response_type = XCB_CLIENT_MESSAGE, .format = 32,
                        .window = w, .type = moveresize,
                        .data.data32 = {(uint32_t)e->root_x, (uint32_t)e->root_y,
                                        8, e->detail, 1}};
                    xcb_ungrab_pointer(c, e->time);
                    xcb_send_event(c, 0, s->root,
                                   XCB_EVENT_MASK_SUBSTRUCTURE_REDIRECT |
                                   XCB_EVENT_MASK_SUBSTRUCTURE_NOTIFY,
                                   (const char *)&move);
                    xcb_flush(c);
                }
            } else if (type == XCB_KEY_PRESS && ready) {
                xcb_key_press_event_t *e = (void *)event;
#ifdef AETHER_EWMH_DIAGNOSTIC
                if (e->detail == 74 && !e->state) {
#ifdef AETHER_EWMH_RESTART
                    diagnostic_bits = restart_snapshot(c, s->root, w, e);
                    diagnostic_seen = 1;
                    redraw = 1;
#else
                    if (!diagnostic_seen) {
#ifdef AETHER_EWMH_DESKTOPS
                        desktops_observe(c, s->root, w, e, &diagnostic_desktops);
                        diagnostic_bits = desktops_bits(&diagnostic_desktops);
#elif defined(AETHER_EWMH_WORKAREAS)
                        workareas_observe(c, s->root, w, e, &diagnostic_workareas);
                        diagnostic_bits = workareas_bits(&diagnostic_workareas);
#elif defined(AETHER_EWMH_FULLSCREEN)
                        fullscreen_observe(c, s->root, w, e, &diagnostic_fullscreen);
                        diagnostic_bits = fullscreen_bits(&diagnostic_fullscreen);
#elif defined(AETHER_EWMH_LIFECYCLE)
                        lifecycle_observe(c, s->root, w, e, &diagnostic_lifecycle);
                        diagnostic_bits = lifecycle_bits(&diagnostic_lifecycle);
#else
                        diagnostic_bits = ewmh_snapshot(c, s->root, w);
#ifdef AETHER_EWMH_GEOMETRY
                        diagnostic_bits |= ewmh_geometry(c, s->root, w);
#endif
#ifdef AETHER_EWMH_ACTIVATION
                        unsigned failure = ewmh_key_guard(e, s->root, w);
                        if (!failure)
                            diagnostic_bits |= ewmh_activation(c, s->root, w,
                                                               e->time, &failure);
                        diagnostic_bits |= failure << 15;
#endif
#endif
                        diagnostic_seen = 1;
                        redraw = 1;
                    }
#endif
                    free(event);
                    continue;
                }
#endif
                unsigned geometry[2];
                switch (window_action(&terminal, e->detail, e->state, geometry)) {
                case CLOSE_WINDOW:
                    free(event);
                    goto done;
                case REQUEST_SIZE:
                    /* Only ConfigureNotify commits the new PTY dimensions. */
                    xcb_configure_window(c, w, XCB_CONFIG_WINDOW_WIDTH |
                                         XCB_CONFIG_WINDOW_HEIGHT, geometry);
                    break;
                case AT_LIMIT:
                    break;
                case SEND_KEY:
                    if (!terminal_enqueue(
                            &terminal,
                            terminal_key(&terminal, e->detail, e->state))) {
                        /* Never let an overflow silently alter a shell command. */
                        free(event);
                        status = 122;
                        goto done;
                    }
                    break;
                }
            } else if (type == XCB_CLIENT_MESSAGE) {
                xcb_client_message_event_t *e = (void *)event;
                if (e->window == w && e->type == protocols && e->format == 32 &&
                    e->data.data32[0] == close) {
                    free(event);
                    goto done;
                }
            } else if (type == XCB_DESTROY_NOTIFY) {
#ifdef AETHER_EWMH_RESTART
                if (restart_destroy((xcb_destroy_notify_event_t *)event)) {
                    sample_focus = 1;
                    free(event);
                    continue;
                }
#endif
                free(event);
                goto done;
            }
            free(event);
        }
        if (xcb_connection_has_error(c)) {
            status = 118;
            break;
        }
#ifdef AETHER_EWMH_RESTART
        if (sample_focus) {
            restart_focus(c, w);
            redraw = 1;
        }
#endif
        if (mapped) {
            unsigned long data, accepted;
            long n =
                master(terminal_front(&terminal),
                       terminal.cols | terminal.rows << 16, &data, &accepted);
            if (n == -32)
                break;
            if (n < 0 || n > 7 || accepted > 1 ||
                (accepted && !terminal.pending)) {
                status = 119;
                break;
            }
            ready = 1;
            if (accepted)
                terminal_ack(&terminal);
            for (long i = 0; i < n; ++i)
                terminal_byte(&terminal, (unsigned char)(data >> (8 * i)));
#ifdef AETHER_EWMH_RESTART
            if (redraw || n || accepted || terminal.pending)
                idle = 0;
#endif
            if (redraw || n)
                draw(c, w, gc);
            redraw = 0;
            if (xcb_flush(c) <= 0) {
                status = 120;
                break;
            }
        }
        int delay = 1;
#ifdef AETHER_EWMH_RESTART
        /* Avoid polling X and the master in a tight loop during recapture.
         * Keep queued input and output on the ordinary fast path. */
        if (mapped && idle)
            delay = 40;
#endif
        if (poll(NULL, 0, delay)) {
            status = 121;
            break;
        }
    }
done:
#ifdef AETHER_EWMH_LIFECYCLE
    lifecycle_cleanup(&diagnostic_lifecycle);
#endif
    xcb_destroy_window(c, w);
    xcb_free_gc(c, gc);
    xcb_flush(c);
    xcb_disconnect(c);
    return status;
}
