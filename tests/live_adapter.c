/* SPDX-License-Identifier: BSD-2-Clause */
/* Drive an isolated pair of visible adapters. The controller chooses phases
 * out of band. No test opcode or role hint goes over the service channel. */
#define _GNU_SOURCE
#include "aether_desktop_socket.h"
#include <errno.h>
#include <poll.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>

int __wrap_socket(int, int, int);
int __wrap_connect(int, const struct sockaddr *, socklen_t);
int __wrap_bind(int, const struct sockaddr *, socklen_t);
int __wrap_listen(int, int);
int __wrap_accept(int, struct sockaddr *, socklen_t *);
int __wrap_poll(struct pollfd *, nfds_t, int);

static const struct sockaddr_un paths[] = {
    {.sun_family = AF_UNIX, .sun_path = "/tmp/.X11-unix/X0"},
    {.sun_family = AF_UNIX, .sun_path = "/tmp/f"},
};

static int receive(int fd, const char *expected, size_t n)
{
    char data[16];
    return n <= sizeof(data) && aether_desktop_socket_read(fd, data, n) == (ssize_t)n &&
           !memcmp(data, expected, n);
}

#define CHECK(ok) do { if (!(ok)) return __LINE__; } while (0)

int live_adapter_step(int command, int phase)
{
    const struct sockaddr *own = (const struct sockaddr *)&paths[!!command];
    const struct sockaddr *other = (const struct sockaddr *)&paths[!command];
    socklen_t len = sizeof(paths[0]);
    struct pollfd p = {16, POLLOUT, 0};
    const char data[] = "0123456789abcdefABCDEFGHIJKLMNOP";
    char byte;
    struct timespec start, end;
    switch (phase) {
    case 'L':
        CHECK(__wrap_socket(AF_UNIX, SOCK_STREAM, 0) == 16);
        CHECK(__wrap_bind(16, own, len) == 0);
        CHECK(__wrap_listen(16, 2) == 0);
        break;
    case 'C':
        CHECK(__wrap_socket(AF_UNIX, SOCK_STREAM, 0) == 16);
        CHECK(__wrap_connect(16, other, len) == -1 && errno == EACCES);
        CHECK(__wrap_connect(16, own, len) == 0);
        break;
    case 'A':
        CHECK(__wrap_accept(16, NULL, NULL) == 17);
        break;
    case 'F':
        CHECK(aether_desktop_socket_write(16, data, 32) == 16);
        if (!command)
            CHECK(aether_desktop_socket_write(16, data + 16, 16) == 16);
        /* EAGAIN on the Aether wire is 11 even on a Darwin host. */
        CHECK(aether_desktop_socket_write(16, "!", 1) == -1 && errno == 11);
        CHECK(!clock_gettime(CLOCK_MONOTONIC, &start));
        CHECK(__wrap_poll(&p, 1, 5) == 0 && !p.revents);
        CHECK(!clock_gettime(CLOCK_MONOTONIC, &end));
        CHECK((end.tv_sec - start.tv_sec) * 1000000000LL +
              end.tv_nsec - start.tv_nsec >= 5000000);
        break;
    case 'I':
        CHECK(__wrap_poll(&p, 1, 500) == -1 && errno == EINTR && !p.revents);
        break;
    case 'R':
        CHECK(receive(17, "012", 3));
        break;
    case 'W':
        CHECK(__wrap_poll(&p, 1, 0) == 1 && p.revents == POLLOUT);
        CHECK(aether_desktop_socket_write(16, "xyz!", 4) == 3);
        break;
    case 'D':
        CHECK(receive(17, "3456789abcdef", 13));
        if (!command)
            CHECK(receive(17, data + 16, 16));
        CHECK(receive(17, "xyz", 3));
        CHECK(aether_desktop_socket_read(17, &byte, 1) == -1 && errno == 11);
        CHECK(aether_desktop_socket_write(17, "tail", 4) == 4);
        CHECK(aether_desktop_socket_close(17) == 0);
        break;
    case 'H': /* Server exited without replying or closing its endpoints. */
    case 'E':
        p.events = POLLIN | POLLOUT;
        CHECK(__wrap_poll(&p, 1, 0) == 1 && p.revents == (POLLIN | POLLHUP));
        if (phase == 'E')
            CHECK(receive(16, "tail", 4));
        CHECK(aether_desktop_socket_read(16, &byte, 1) == 0);
        CHECK(aether_desktop_socket_write(16, "!", 1) == -1 && errno == EPIPE);
        CHECK(!aether_desktop_socket_close(16));
        CHECK(aether_desktop_socket_read(16, &byte, 1) == -1 && errno == EBADF);
        break;
    case 'N':
        CHECK(aether_desktop_socket_read(16, &byte, 1) == -1 && errno == 11);
        CHECK(aether_desktop_socket_write(16, "new", 3) == 3);
        CHECK(!aether_desktop_socket_close(16));
        break;
    case 'Q':
        CHECK(receive(17, "new", 3));
        CHECK(!aether_desktop_socket_read(17, &byte, 1));
        CHECK(!aether_desktop_socket_close(17));
        CHECK(!aether_desktop_socket_close(16));
        break;
    default:
        return -1;
    }
    return 0;
}
