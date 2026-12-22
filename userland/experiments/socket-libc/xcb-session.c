/* SPDX-License-Identifier: BSD-2-Clause */
/* One real libxcb client and a strict, independent X11 wire test peer. */
#include "socket-libc.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <xcb/xcb.h>

/* This closed client owns no indefinite wait authority. Fail the connection
 * on a stall instead of asking libxcb to retry a fabricated readiness event. */
extern int __real_poll(struct pollfd *, nfds_t, int);
int __wrap_poll(struct pollfd *fds, nfds_t count, int ms)
{
    if (ms != -1)
        return __real_poll(fds, count, ms);
    int n = __real_poll(fds, count, 100);
    if (!n) {
        errno = ETIMEDOUT;
        return -1;
    }
    return n;
}

static int transfer(int fd, void *data, size_t size, int output)
{
    unsigned char *p = data;
    while (size) {
        struct pollfd f = {fd, output ? POLLOUT : POLLIN, 0};
        if (poll(&f, 1, 100) != 1 || !(f.revents & f.events))
            return 0;
        ssize_t n = output ? write(fd, p, size) : read(fd, p, size);
        if (n <= 0 || (size_t)n > size)
            return 0;
        p += n;
        size -= n;
    }
    return 1;
}

/* X11 little-endian setup. Slots are admitted before this handshake. */
struct setup_packet {
    xcb_setup_t setup;
    char vendor[4];
    xcb_format_t format;
    xcb_screen_t screen;
    xcb_depth_t depth;
    xcb_visualtype_t visual;
};
_Static_assert(sizeof(struct setup_packet) == 124, "X11 setup layout");
static int serve(int fd)
{
    xcb_setup_request_t request;
    if (!transfer(fd, &request, sizeof request, 0) ||
        request.byte_order != 'l' || request.protocol_major_version != 11 ||
        request.protocol_minor_version ||
        request.authorization_protocol_name_len ||
        request.authorization_protocol_data_len)
        return 101;
    struct setup_packet wire = {
        .setup = {.status = 1,
                  .protocol_major_version = 11,
                  .length = (sizeof wire - 8) / 4,
                  .release_number = 1,
                  .resource_id_base = 0x200000,
                  .resource_id_mask = 0x1fffff,
                  .vendor_len = 4,
                  .maximum_request_length = 65535,
                  .roots_len = 1,
                  .pixmap_formats_len = 1,
                  .bitmap_format_scanline_unit = 32,
                  .bitmap_format_scanline_pad = 32,
                  .min_keycode = 8,
                  .max_keycode = 255},
        .vendor = {'A', 'E', 'T', 'H'},
        .format = {.depth = 24, .bits_per_pixel = 32, .scanline_pad = 32},
        .screen = {.root = 0x100,
                   .default_colormap = 0x101,
                   .white_pixel = 0xffffff,
                   .width_in_pixels = 320,
                   .height_in_pixels = 240,
                   .width_in_millimeters = 85,
                   .height_in_millimeters = 64,
                   .min_installed_maps = 1,
                   .max_installed_maps = 1,
                   .root_visual = 0x102,
                   .root_depth = 24,
                   .allowed_depths_len = 1},
        .depth = {.depth = 24, .visuals_len = 1},
        .visual = {.visual_id = 0x102,
                   ._class = XCB_VISUAL_CLASS_TRUE_COLOR,
                   .bits_per_rgb_value = 8,
                   .colormap_entries = 256,
                   .red_mask = 0xff0000,
                   .green_mask = 0xff00,
                   .blue_mask = 0xff}};
    if (!transfer(fd, &wire, sizeof wire, 1))
        return 102;
    xcb_get_input_focus_request_t query;
    if (!transfer(fd, &query, sizeof query, 0) ||
        query.major_opcode != XCB_GET_INPUT_FOCUS || query.length != 1)
        return 103;
    unsigned char reply[32] = {1, 0, 1, 0, 0, 0, 0, 0, 0, 1};
    if (!transfer(fd, reply, sizeof reply, 1))
        return 104;
    /* Keep the peer live through both halves of the reply. */
    struct pollfd f = {fd, POLLIN, 0};
    return poll(&f, 1, 100) == 1 && (f.revents & POLLHUP) &&
                   read(fd, reply, 1) == 0
               ? 0
               : 105;
}

extern int aesp_storage_empty(void);
int aesp_xcb(int fd, int server)
{
    if (server)
        return serve(fd);
    xcb_connection_t *c = xcb_connect_to_fd(fd, NULL);
    if (xcb_connection_has_error(c))
        return 106;
    const xcb_setup_t *setup = xcb_get_setup(c);
    xcb_screen_iterator_t roots = xcb_setup_roots_iterator(setup);
    if (setup->protocol_major_version != 11 || setup->vendor_len != 4 ||
        memcmp(xcb_setup_vendor(setup), "AETH", 4) || roots.rem != 1 ||
        roots.data->width_in_pixels != 320 ||
        roots.data->height_in_pixels != 240 || roots.data->root_depth != 24 ||
        roots.data->root != 0x100 || xcb_get_file_descriptor(c) != fd ||
        fcntl(fd, F_GETFD) != FD_CLOEXEC)
        return 107;
    xcb_get_input_focus_cookie_t cookie = xcb_get_input_focus(c);
    xcb_generic_error_t *error = NULL;
    xcb_get_input_focus_reply_t *reply =
        xcb_get_input_focus_reply(c, cookie, &error);
    if (error || !reply || cookie.sequence != 1 || reply->sequence != 1 ||
        reply->focus != roots.data->root || xcb_connection_has_error(c))
        return 108;
    free(reply);
    xcb_disconnect(c);
    return aesp_storage_empty() && fcntl(fd, F_GETFD) == -1 && errno == EBADF
               ? 0
               : 109;
}
