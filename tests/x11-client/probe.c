// SPDX-License-Identifier: BSD-2-Clause
/* Host-only preparation for Aether #247. main never opens an X connection. */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <xcb/xcb.h>
#include <xcb/randr.h>
#include <xcb/xkb.h>

enum { PROBE_SIDE = 64 };

/* Future callers supply an admitted connected FD and explicit session auth.
 * XCB takes FD ownership. These helpers are linked, never called by main.
 * The eventual driver must bound all reply/event waits and settle every cookie.
 */
xcb_connection_t *probe_attach(int fd, xcb_auth_info_t *auth)
{
    return xcb_connect_to_fd(fd, auth);
}

struct probe_requests {
    xcb_window_t window;
    xcb_gcontext_t gc;
    xcb_void_cookie_t create, create_gc, map, draw;
    xcb_randr_query_version_cookie_t randr;
    xcb_xkb_use_extension_cookie_t xkb;
};

struct probe_requests probe_begin(xcb_connection_t *connection,
                                  const xcb_screen_t *screen)
{
    struct probe_requests requests = {0};
    const uint32_t attributes[] = {
        screen->black_pixel,
        XCB_EVENT_MASK_STRUCTURE_NOTIFY | XCB_EVENT_MASK_EXPOSURE
    };
    const xcb_rectangle_t rectangle = {0, 0, PROBE_SIDE / 2, PROBE_SIDE};
    requests.window = xcb_generate_id(connection);
    requests.gc = xcb_generate_id(connection);
    requests.create = xcb_create_window_checked(
        connection, screen->root_depth, requests.window, screen->root,
        0, 0, PROBE_SIDE, PROBE_SIDE, 0, XCB_WINDOW_CLASS_INPUT_OUTPUT,
        screen->root_visual, XCB_CW_BACK_PIXEL | XCB_CW_EVENT_MASK, attributes);
    requests.create_gc = xcb_create_gc_checked(
        connection, requests.gc, requests.window, XCB_GC_FOREGROUND,
        &screen->white_pixel);
    requests.map = xcb_map_window_checked(connection, requests.window);
    requests.draw = xcb_poly_fill_rectangle_checked(
        connection, requests.window, requests.gc, 1, &rectangle);
    requests.randr = xcb_randr_query_version(connection, 1, 5);
    requests.xkb = xcb_xkb_use_extension(connection, 1, 0);
    return requests;
}

/* Request each sample after the final Expose and repaint/check round trip.
 * Validate depth/visual/data length in the replies before decoding their data.
 */
xcb_get_image_cookie_t probe_sample(xcb_connection_t *connection,
                                   xcb_window_t window, bool white)
{
    return xcb_get_image(connection, XCB_IMAGE_FORMAT_Z_PIXMAP, window,
                         white ? 16 : 48, 32, 1, 1, UINT32_MAX);
}

bool probe_extensions(uint32_t major, uint32_t minor,
                      const xcb_xkb_use_extension_reply_t *xkb)
{
    return (major > 1 || (major == 1 && minor >= 5)) && xkb != NULL &&
           xkb->supported && xkb->serverMajor == 1;
}

struct probe_events { bool mapped, exposed; };

void probe_event(struct probe_events *seen, xcb_window_t window,
                 const void *event)
{
    /* The upper bit denotes SendEvent, not the event opcode. */
    switch (*(const uint8_t *)event & 0x7f) {
    case XCB_MAP_NOTIFY: {
        const xcb_map_notify_event_t *map = (const void *)event;
        if (map->window == window) seen->mapped = true;
        break;
    }
    case XCB_EXPOSE: {
        const xcb_expose_event_t *expose = (const void *)event;
        if (expose->window == window && expose->count == 0) seen->exposed = true;
        break;
    }
    }
}

/* Deliberately restricted to the proposed depth-24, 32-bpp TrueColor trial.
 * Scanline padding and server byte order are checked independently of the host.
 */
bool probe_pixel(const uint8_t *data, size_t length, uint8_t depth,
                 uint8_t bits_per_pixel, uint8_t scanline_pad, uint8_t byte_order,
                 const xcb_visualtype_t *visual, uint32_t expected)
{
    if (depth != 24 || bits_per_pixel != 32 || scanline_pad != 32 ||
        length != 4 || visual->_class != XCB_VISUAL_CLASS_TRUE_COLOR ||
        (byte_order != XCB_IMAGE_ORDER_LSB_FIRST &&
         byte_order != XCB_IMAGE_ORDER_MSB_FIRST)) return false;
    const uint32_t red = visual->red_mask, green = visual->green_mask;
    const uint32_t blue = visual->blue_mask, mask = red | green | blue;
    if (red == 0 || green == 0 || blue == 0 || (red & green) != 0 ||
        (red & blue) != 0 || (green & blue) != 0 || mask != 0x00ffffff)
        return false;
    uint32_t value = 0;
    for (size_t i = 0; i < 4; ++i) {
        const size_t shift = byte_order == XCB_IMAGE_ORDER_LSB_FIRST ? i : 3 - i;
        value |= (uint32_t)data[i] << (8 * shift);
    }
    return (value & mask) == (expected & mask);
}

/* Return a source line on failure without asserting away checks under NDEBUG. */
#define REQUIRE(condition) do { if (!(condition)) return __LINE__; } while (0)

static int self_test(void)
{
    xcb_visualtype_t visual = {0};
    visual._class = XCB_VISUAL_CLASS_TRUE_COLOR;
    visual.red_mask = 0xff0000;
    visual.green_mask = 0x00ff00;
    visual.blue_mask = 0x0000ff;
    const uint8_t little[] = {0x56, 0x34, 0x12, 0xab};
    const uint8_t big[] = {0xab, 0x12, 0x34, 0x56};
    const uint8_t white[] = {255, 255, 255, 0};
    const uint8_t black[] = {0, 0, 0, 0};
    REQUIRE(probe_pixel(white, 4, 24, 32, 32, 0, &visual, 0xffffff));
    REQUIRE(probe_pixel(black, 4, 24, 32, 32, 0, &visual, 0));
    REQUIRE(probe_pixel(little, 4, 24, 32, 32, XCB_IMAGE_ORDER_LSB_FIRST,
                        &visual, 0x123456));
    REQUIRE(probe_pixel(big, 4, 24, 32, 32, XCB_IMAGE_ORDER_MSB_FIRST,
                        &visual, 0x123456));
    REQUIRE(!probe_pixel(big, 4, 24, 32, 32, XCB_IMAGE_ORDER_LSB_FIRST,
                         &visual, 0x123456));
    REQUIRE(!probe_pixel(little, 4, 24, 32, 32, 2, &visual, 0x123456));
    REQUIRE(!probe_pixel(little, 3, 24, 32, 32, 0, &visual, 0x123456));
    REQUIRE(!probe_pixel(little, 4, 16, 16, 32, 0, &visual, 0x123456));
    REQUIRE(!probe_pixel(little, 4, 24, 32, 16, 0, &visual, 0x123456));
    REQUIRE(!probe_pixel(little, 4, 24, 32, 32, 0, &visual, 0));
    visual.green_mask = visual.red_mask;
    REQUIRE(!probe_pixel(little, 4, 24, 32, 32, 0, &visual, 0x123456));
    visual.green_mask = 0x00ff00;
    visual._class = XCB_VISUAL_CLASS_PSEUDO_COLOR;
    REQUIRE(!probe_pixel(little, 4, 24, 32, 32, 0, &visual, 0x123456));

    xcb_xkb_use_extension_reply_t xkb = {0};
    xkb.supported = 1;
    xkb.serverMajor = 1;
    REQUIRE(probe_extensions(1, 5, &xkb));
    REQUIRE(probe_extensions(2, 0, &xkb));
    REQUIRE(!probe_extensions(1, 4, &xkb));
    REQUIRE(!probe_extensions(0, 9, &xkb));
    REQUIRE(!probe_extensions(1, 5, NULL));
    xkb.supported = 0;
    REQUIRE(!probe_extensions(1, 5, &xkb));
    xkb.supported = 1;
    xkb.serverMajor = 2;
    REQUIRE(!probe_extensions(1, 5, &xkb));

    struct probe_events seen = {0};
    xcb_map_notify_event_t map = {0};
    map.response_type = XCB_MAP_NOTIFY;
    map.window = 8;
    probe_event(&seen, 7, (const void *)&map);
    REQUIRE(!seen.mapped);
    map.window = 7;
    probe_event(&seen, 7, (const void *)&map);
    REQUIRE(seen.mapped && !seen.exposed);
    xcb_expose_event_t expose = {0};
    expose.response_type = XCB_EXPOSE | 0x80;
    expose.window = 8;
    probe_event(&seen, 7, &expose);
    REQUIRE(!seen.exposed);
    expose.window = 7;
    expose.count = 1;
    probe_event(&seen, 7, (const void *)&expose);
    REQUIRE(!seen.exposed);
    expose.count = 0;
    probe_event(&seen, 7, (const void *)&expose);
    REQUIRE(seen.exposed);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 2 || strcmp(argv[1], "--self-test") != 0) {
        fputs("usage: x11-client-probe --self-test\n", stderr);
        return 2;
    }
    int failure = self_test();
    if (failure != 0) {
        fprintf(stderr, "x11-client self-test failed at line %d\n", failure);
        return 1;
    }
    return 0;
}
