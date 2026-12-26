/* SPDX-License-Identifier: BSD-2-Clause */
#include "socket-libc.h"
#include "../../../user/native-memory/adapter.h"
#include <errno.h>
#include <string.h>
static _Thread_local volatile unsigned tls_word = 17;
#ifdef AESP_XCB
extern int aesp_xcb(int fd, int server);
#endif
static void yield(void) { memtrap(0x1fffe, 0, 0, 0, 0); }
static int readable(int fd)
{
    struct pollfd p = {fd, POLLIN, 0};
    int n = poll(&p, 1, 100);
    return n > 0 && (p.revents & POLLIN);
}
int main(int argc, char **argv)
{
    if (tls_word != 17 || argc < 1)
        return 81;
    if (memtrap(0x28013, 0, 0, 0, 0) != -13 ||
        memtrap(0x28014, 0, 0, 0, 0) != -38)
        return 100;
    uint64_t before, after;
    struct aesp_context *runtime = aesp_runtime();
    if (!runtime || !runtime->now || runtime->now(&before))
        return 98;
    if (poll(NULL, 0, 1) != 0 || runtime->now(&after) || after < before ||
        after - before < 1000000)
        return 99;
    int server = strcmp(argv[0], "client") == 0;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0);
    if (fd < 0)
        return 82;
    struct sockaddr_un addr = {.sun_family = AF_UNIX, .sun_path = "x11"};
    if (server) {
        if (connect(fd, (struct sockaddr *)&addr, sizeof addr) != -1 ||
            errno != EACCES)
            return 96;
        if (bind(fd, (struct sockaddr *)&addr, sizeof addr) || listen(fd, 1))
            return 83;
        if (!readable(fd))
            return 84;
        int peer = accept(fd, 0, 0);
        if (peer < 0)
            return 85;
        char b[16];
        if (!readable(peer) || recv(peer, b, sizeof b, 0) != 6 ||
            memcmp(b, "hello!", 6))
            return 86;
        struct iovec v[2] = {{"Go", 2}, {" X11", 4}};
        if (writev(peer, v, 2) != 6)
            return 87;
        if (!readable(peer) || recv(peer, b, 1, 0) != 1 || b[0] != '!')
            return 88;
#ifdef AESP_XCB
        int result = aesp_xcb(peer, 1);
        if (result)
            return result;
#endif
        if (close(peer) || close(fd))
            return 89;
    } else {
        if (bind(fd, (struct sockaddr *)&addr, sizeof addr) != -1 ||
            errno != EACCES)
            return 97;
        int connected = 0;
        for (unsigned i = 0; i < 100000; ++i) {
            if (connect(fd, (struct sockaddr *)&addr, sizeof addr) == 0) {
                connected = 1;
                break;
            }
            if (errno != EBUSY)
                return 90;
            yield();
        }
        if (!connected)
            return 91;
        struct iovec v[3] = {{"he", 2}, {"llo", 3}, {"!", 1}};
        if (writev(fd, v, 3) != 6)
            return 92;
        char b[16];
        if (!readable(fd) || recv(fd, b, sizeof b, 0) != 6 ||
            memcmp(b, "Go X11", 6))
            return 93;
        if (write(fd, "!", 1) != 1)
            return 94;
#ifdef AESP_XCB
        int result = aesp_xcb(fd, 0);
        if (result)
            return result;
#else
        if (close(fd))
            return 95;
#endif
    }
    return 0;
}
