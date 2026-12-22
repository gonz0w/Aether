/* SPDX-License-Identifier: BSD-2-Clause */
#include "socket-libc.h"
#include <errno.h>
#include <stdlib.h>
#include <xcb/xcb.h>
#include <xcb/randr.h>
#include <xcb/xkb.h>
static _Thread_local volatile unsigned tls_word = 17;
extern int aesp_storage_empty(void);
extern int __real_poll(struct pollfd *, nfds_t, int);
int __wrap_poll(struct pollfd *p, nfds_t n, int ms)
{
    int result = __real_poll(p, n, ms == -1 ? 100 : ms);
    if (!result && ms == -1) {
        errno = ETIMEDOUT;
        return -1;
    }
    return result;
}
static uint32_t pixel(const unsigned char *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}
/* Both replies are settled even when the first negotiation fails. */
static int extensions(xcb_connection_t *c)
{
    xcb_randr_query_version_cookie_t rr = xcb_randr_query_version(c, 1, 5);
    xcb_xkb_use_extension_cookie_t kb = xcb_xkb_use_extension(c, 1, 0);
    xcb_generic_error_t *rr_error = NULL, *kb_error = NULL;
    xcb_randr_query_version_reply_t *r = xcb_randr_query_version_reply(c, rr, &rr_error);
    xcb_xkb_use_extension_reply_t *k = xcb_xkb_use_extension_reply(c, kb, &kb_error);
    int accepted = !rr_error && !kb_error && r && k &&
        r->response_type == 1 && k->response_type == 1 &&
        !r->length && !k->length &&
        (r->major_version > 1 || (r->major_version == 1 && r->minor_version >= 5)) &&
        k->supported == 1 && k->serverMajor == 1;
    free(rr_error);
    free(kb_error);
    free(r);
    free(k);
    return accepted;
}
int main(void)
{
    if (tls_word != 17)
        return 110;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0);
    if (fd < 0)
        return 111;
    struct sockaddr_un address = {.sun_family = AF_UNIX, .sun_path = "x11"};
    struct aesp_context *runtime = aesp_runtime();
    uint64_t start, now;
    if (!runtime || !runtime->now || runtime->now(&start) ||
        start > UINT64_MAX - 5000000000ULL)
        return 113;
    int connected = 0;
    for (unsigned i = 0; i < 100000; ++i) {
        if (!connect(fd, (struct sockaddr *)&address, sizeof address)) {
            connected = 1;
            break;
        }
        if (errno != EBUSY)
            return 112;
        if (runtime->now(&now) || now < start || now - start >= 5000000000ULL)
            return 113;
        if (poll(NULL, 0, 1))
            return 113;
    }
    if (!connected)
        return 114;
    xcb_connection_t *c = xcb_connect_to_fd(fd, NULL);
    if (!c || xcb_connection_has_error(c))
        return 115;
    if (!extensions(c)) {
        xcb_disconnect(c);
        return 123;
    }
    const xcb_setup_t *setup = xcb_get_setup(c);
    xcb_screen_iterator_t roots = xcb_setup_roots_iterator(setup);
    if (setup->protocol_major_version != 11 ||
        setup->image_byte_order != XCB_IMAGE_ORDER_LSB_FIRST || roots.rem != 1)
        return 116;
    const xcb_screen_t *screen = roots.data;
    if (screen->width_in_pixels != 320 || screen->height_in_pixels != 240 ||
        screen->root_depth != 24)
        return 117;
    int format_ok = 0;
    for (xcb_format_iterator_t f = xcb_setup_pixmap_formats_iterator(setup);
         f.rem; xcb_format_next(&f))
        if (f.data->depth == 24 && f.data->bits_per_pixel == 32)
            format_ok = 1;
    if (!format_ok)
        return 118;
    xcb_gcontext_t gc = xcb_generate_id(c);
    uint32_t color = screen->black_pixel;
    xcb_create_gc(c, gc, screen->root, XCB_GC_FOREGROUND, &color);
    xcb_rectangle_t background = {0, 0, 16, 16};
    xcb_poly_fill_rectangle(c, screen->root, gc, 1, &background);
    color = screen->white_pixel;
    xcb_change_gc(c, gc, XCB_GC_FOREGROUND, &color);
    xcb_rectangle_t rectangle = {10, 10, 4, 4};
    xcb_poly_fill_rectangle(c, screen->root, gc, 1, &rectangle);
    xcb_get_image_cookie_t request = xcb_get_image(
        c, XCB_IMAGE_FORMAT_Z_PIXMAP, screen->root, 0, 0, 16, 16, 0xffffff);
    xcb_generic_error_t *error = NULL;
    xcb_get_image_reply_t *reply = xcb_get_image_reply(c, request, &error);
    if (error || !reply || reply->depth != 24 ||
        xcb_get_image_data_length(reply) != 1024)
        return 119;
    const unsigned char *data = xcb_get_image_data(reply);
    uint32_t white = screen->white_pixel & 0xffffff,
             black = screen->black_pixel & 0xffffff;
    if (white == black)
        return 120;
    for (unsigned y = 0; y < 16; ++y)
        for (unsigned x = 0; x < 16; ++x) {
            uint32_t expected =
                (x >= 10 && x < 14 && y >= 10 && y < 14) ? white : black;
            if ((pixel(data + (y * 16 + x) * 4) & 0xffffff) != expected)
                return 120;
        }
    free(reply);
    xcb_free_gc(c, gc);
    xcb_disconnect(c);
    if (!aesp_storage_empty())
        return 121;
    return aesp_complete() ? 122 : 0;
}
