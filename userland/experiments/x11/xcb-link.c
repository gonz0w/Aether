// SPDX-License-Identifier: BSD-2-Clause
/* Link witness only. No session or descriptor admission policy is selected. */
#include <errno.h>
#include <xcb/xcb.h>
#include <xcb/randr.h>
#include <xcb/xkb.h>

static _Thread_local volatile unsigned tls_word = 17;
static xcb_connection_t *(*volatile attach)(int, xcb_auth_info_t *) = xcb_connect_to_fd;
static xcb_randr_query_version_cookie_t (*volatile randr)(xcb_connection_t *, uint32_t, uint32_t) = xcb_randr_query_version;
static xcb_xkb_use_extension_cookie_t (*volatile xkb)(xcb_connection_t *, uint16_t, uint16_t) = xcb_xkb_use_extension;

int main(void)
{
    return tls_word != 17 || attach == 0 || randr == 0 || xkb == 0;
}

/* Required SDK hook. The link witness has no installed descriptor owner. */
long __aether_io(unsigned long operation, unsigned long a, unsigned long b, unsigned long c)
{
    (void)operation; (void)a; (void)b; (void)c;
    return -ENOSYS;
}
