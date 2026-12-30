/* SPDX-License-Identifier: BSD-2-Clause */
/* Separate ABI 17 entry. Only the original drawing client may send COMPLETE,
 * after every diagnostic and a second independent X connection succeed. */
#include "socket-libc.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>

#ifndef AESP_HOST_TEST
#include <xcb/xcb.h>

extern int candidate_streams(void);
extern int candidate_seat(void);
extern int candidate_draw(void);
extern int aesp_storage_empty(void);
#endif

/* Use the real private connection owner before the X listener needs the pair.
 * No synthetic interruption or wall-clock substitution in this image. */
static int pressure(void)
{
    int fd[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, fd))
        return 1;
    const char data[] = "0123456789abcdefABCDEFGHIJKLMNOP";
    char bytes[32];
    struct pollfd blocked = {fd[0], POLLOUT, 0};
    int ok = write(fd[0], data, 32) == 16 &&
             write(fd[0], data + 16, 16) == 16 &&
             write(fd[0], "!", 1) == -1 && errno == EAGAIN &&
             poll(&blocked, 1, 5) == 0 && !blocked.revents &&
             read(fd[1], bytes, 3) == 3 && !memcmp(bytes, data, 3) &&
             write(fd[0], "xyz!", 4) == 3 &&
             read(fd[1], bytes, 16) == 16 &&
             read(fd[1], bytes + 16, 16) == 16 &&
             !memcmp(bytes, data + 3, 29) && !memcmp(bytes + 29, "xyz", 3) &&
             write(fd[1], "end", 3) == 3;
    int closed = close(fd[1]);
    ok = ok && !closed && read(fd[0], bytes, sizeof bytes) == 3 &&
         !memcmp(bytes, "end", 3) && read(fd[0], bytes, 1) == 0 &&
         write(fd[0], "!", 1) == -1 && errno == EPIPE;
    return close(fd[0]) || !ok;
}

#ifdef AESP_HOST_TEST
static struct aesp_context fixture;
static uint64_t elapsed;
static int now(uint64_t *value) { *value = elapsed; return 0; }
static void advance(void) { elapsed += 500000; }
struct aesp_context *aesp_runtime(void) { return &fixture; }
extern int aesp_test_control(void *, unsigned);

int aesp_test_run(void *transport,
                  int (*dispatch)(void *, const struct aesp_request *, struct aesp_reply *))
{
    fixture = (struct aesp_context){
        .reserved = 7, .transport = transport, .call = dispatch, .now = now, .yield = advance};
    aesp_test_control(transport, 1);
    return pressure() || elapsed != 5000000 || !aesp_test_control(transport, 4);
}
#else
static int notification(xcb_connection_t *c)
{
    const xcb_setup_t *setup = xcb_get_setup(c);
    if (!setup || setup->protocol_major_version != 11)
        return 0;
    xcb_screen_iterator_t roots = xcb_setup_roots_iterator(setup);
    if (roots.rem != 1)
        return 0;
    xcb_window_t root = roots.data->root;
    uint32_t mask = XCB_EVENT_MASK_PROPERTY_CHANGE;
    xcb_change_window_attributes(c, root, XCB_CW_EVENT_MASK, &mask);
    xcb_void_cookie_t sent = xcb_change_property(c, XCB_PROP_MODE_REPLACE,
        root, XCB_ATOM_WM_NAME, XCB_ATOM_STRING, 8, 4, "R1-X");
    /* The reply orders the event before inspection. Deleting the temporary
     * property on read also generates a second notification. */
    xcb_get_property_cookie_t query = xcb_get_property(c, 1, root,
        XCB_ATOM_WM_NAME, XCB_ATOM_STRING, 0, 1);
    xcb_generic_error_t *error = NULL;
    xcb_get_property_reply_t *value = xcb_get_property_reply(c, query, &error);
    int ok = !error && value && value->response_type == 1 &&
             value->type == XCB_ATOM_STRING && value->format == 8 &&
             value->length == 1 && !value->bytes_after &&
             xcb_get_property_value_length(value) == 4 &&
             !memcmp(xcb_get_property_value(value), "R1-X", 4);
    free(error);
    free(value);
    xcb_generic_event_t *event = xcb_poll_for_queued_event(c);
    if (event && event->response_type == XCB_PROPERTY_NOTIFY) {
        const xcb_property_notify_event_t *n = (const void *)event;
        ok = ok && n->sequence == (uint16_t)sent.sequence &&
             n->window == root && n->atom == XCB_ATOM_WM_NAME &&
             n->state == XCB_PROPERTY_NEW_VALUE;
    } else {
        ok = 0;
    }
    free(event);
    return ok && !xcb_connection_has_error(c);
}

static int first_connection(void)
{
    struct aesp_context *runtime = aesp_runtime();
    uint64_t start, now;
    if (!runtime || !runtime->now || runtime->now(&start))
        return 1;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0);
    if (fd < 0)
        return 1;
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = "x11"};
    /* A client cannot acquire the server's listener role by supplying its name. */
    if (bind(fd, (struct sockaddr *)&addr, sizeof addr) == -1 && errno == EACCES) {
        for (unsigned i = 0; i < 100000; ++i) {
            if (!connect(fd, (struct sockaddr *)&addr, sizeof addr)) {
                xcb_connection_t *c = xcb_connect_to_fd(fd, NULL);
                int ok = c && !xcb_connection_has_error(c) && notification(c);
                if (c)
                    xcb_disconnect(c);
                return !ok || !aesp_storage_empty();
            }
            if (errno != EBUSY || runtime->now(&now) || now < start ||
                now - start >= 5000000000ULL || poll(NULL, 0, 1))
                break;
        }
    }
    close(fd);
    return 1;
}

int main(void)
{
    if (candidate_streams()) return 124;
    if (candidate_seat()) return 125;
    if (pressure()) return 126;
    if (first_connection()) return 127;
    return candidate_draw();
}
#endif
