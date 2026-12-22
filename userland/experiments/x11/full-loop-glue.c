/* SPDX-License-Identifier: BSD-2-Clause */
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "../../../user/native-memory/adapter.h"
extern unsigned long aesp_clock_token;
extern int __real_poll(struct pollfd *, nfds_t, int);
/* The stream adapter bounds each wait. Repeat slices for long caller waits. */
int __wrap_poll(struct pollfd *fds, nfds_t count, int timeout)
{
    if (timeout < -1) {
        errno = EINVAL;
        return -1;
    }
    unsigned attempts = 0;
    do {
        int slice = timeout < 0 || timeout > 100 ? 100 : timeout;
        int ready = __real_poll(fds, count, slice);
        if (ready || timeout == 0)
            return ready;
        if (timeout > 0) {
            timeout -= slice;
            if (!timeout)
                return 0;
        }
    } while (++attempts < 100000);
    errno = ETIMEDOUT;
    return -1;
}
int __wrap_clock_gettime(clockid_t clock, struct timespec *out)
{
    if (clock != CLOCK_MONOTONIC || !out) {
        errno = EINVAL;
        return -1;
    }
    long n = memtrap(0x28013, aesp_clock_token, 0, 0, 0);
    if (n < 0) {
        errno = (int)-n;
        return -1;
    }
    out->tv_sec = n / 1000000000;
    out->tv_nsec = n % 1000000000;
    return 0;
}
/* A display-name component only, with no hostname resolution or authority. */
int __wrap_gethostname(char *name, size_t size)
{
    static const char hostname[] = "aether";
    if (!name || size < sizeof hostname) {
        errno = ENAMETOOLONG;
        return -1;
    }
    memcpy(name, hostname, sizeof hostname);
    return 0;
}

#include <sys/socket.h>
#include <sys/un.h>
#include <xcb/xcb.h>
/* :0 resolves only to the existing owner-granted private endpoint. */
static xcb_connection_t *connect_display(const char *name, int *screen)
{
    if (!name || strcmp(name, ":0")) {
        errno = EACCES;
        return xcb_connect_to_fd(-1, NULL);
    }
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0);
    if (fd < 0)
        return xcb_connect_to_fd(-1, NULL);
    struct sockaddr_un address = {.sun_family = AF_UNIX};
    memcpy(address.sun_path, "x11", 4);
    if (connect(fd, (const struct sockaddr *)&address, sizeof address)) {
        close(fd);
        return xcb_connect_to_fd(-1, NULL);
    }
    if (screen)
        *screen = 0;
    return xcb_connect_to_fd(fd, NULL);
}
xcb_connection_t *__wrap_xcb_connect(const char *name, int *screen)
{
    return connect_display(name, screen);
}
xcb_connection_t *
__wrap_xcb_connect_to_display_with_auth_info(const char *name,
                                             xcb_auth_info_t *auth, int *screen)
{
    if (auth) {
        errno = EACCES;
        return xcb_connect_to_fd(-1, NULL);
    }
    return connect_display(name, screen);
}
