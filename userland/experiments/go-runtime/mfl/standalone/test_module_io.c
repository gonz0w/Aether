/* SPDX-License-Identifier: BSD-2-Clause */
#define AETHER_MFL_HOST_TEST
#include "module-io.c"
#include <assert.h>
static unsigned char last[32], response[32];
static unsigned reads, writes, signals;
unsigned long getauxval(unsigned long tag)
{
    return tag == 0xa001 ? 11 : tag == 0xa002 ? 12 : 0;
}
long memtrap(unsigned long op, unsigned long cap, unsigned long p,
             unsigned long size, unsigned long spare)
{
    assert(!spare);
    if (op == 0x28013) {
        static unsigned long tick;
        tick += 1000000;
        return tick;
    }
    if (op == 0x1fffe)
        return 0;
    assert(size == 32);
    if (op == 0x24002) {
        assert(cap == 12);
        memcpy(last, (void *)p, 32);
        writes++;
        if (last[0] == 19)
            signals++;
        return 32;
    }
    assert(op == 0x24001 && cap == 11);
    memcpy((void *)p, response, 32);
    reads++;
    return 32;
}
struct evconnlistener *evconnlistener_new(struct event_base *b,
                                          evconnlistener_cb cb, void *ctx,
                                          unsigned flags, int backlog, int fd)
{
    (void)b;
    (void)cb;
    (void)ctx;
    (void)flags;
    assert(backlog == 0 && fd == 7);
    return (void *)(uintptr_t)1;
}
int main(void)
{
    char c = 'z';
    int ends[2];
    assert(__wrap_read(4, &c, 1) == -1 && errno == EBADF);
    assert(__wrap_evutil_make_internal_pipe_(ends) == 0);
    assert(ends[0] == 4 && ends[1] == 5);
    assert(__wrap_evutil_make_internal_pipe_(ends) == -1 && errno == EMFILE);
    assert(__wrap_write(4, &c, 1) == -1 && errno == EBADF);
    assert(__wrap_read(5, &c, 1) == -1 && errno == EBADF);
    assert(__wrap_read(4, &c, 1) == -1 && errno == EAGAIN);
    unsigned char bytes[65] = {1, 2, 3};
    assert(__wrap_write(5, bytes, sizeof bytes) == 64);
    assert(__wrap_write(5, &c, 1) == -1 && errno == EAGAIN);
    assert(!reads && !writes);
    struct pollfd internal[] = {{4, POLLIN, 0}, {5, POLLOUT, 0}};
    assert(__wrap_poll(internal, 2, 0) == 1 && internal[0].revents == POLLIN);
    assert(__wrap_read(4, &c, 1) == 1 && c == 1);
    assert(__wrap_write(5, bytes, 1) == 1);
    assert(__wrap_read(4, bytes, 65) == 64 && bytes[0] == 2 && bytes[63] == 1);
    assert(__wrap_poll(internal, 2, 0) == 1 && internal[1].revents == POLLOUT);
    assert(__wrap_close(5) == 0 && __wrap_read(4, &c, 1) == 0);
    assert(__wrap_poll(internal, 2, 0) == 2 && internal[0].revents == POLLHUP &&
           internal[1].revents == POLLNVAL);
    assert(__wrap_close(4) == 0 && __wrap_close(4) == -1 && errno == EBADF);
    assert(__wrap_evutil_make_internal_pipe_(ends) == -1 && errno == EMFILE);
    assert(__wrap_read(6, &c, 1) == -1 && errno == EBADF);
    assert(__wrap_write(3, &c, 1) == -1 && errno == EBADF);
    assert(__wrap_read(8, &c, 1) == -1 && errno == EBADF);
    assert(__wrap_accept(7, NULL, NULL) == 8);
    assert(__wrap_accept(7, NULL, NULL) == -1 && errno == EAGAIN);
    assert(__wrap_read(3, &c, 1) == -1 && errno == EAGAIN);
    assert(last[0] == 22 && last[1] == 1);
    response[1] = 1;
    response[2] = 'a';
    assert(__wrap_read(3, &c, 1) == 1 && c == 'a');
    unsigned char packet[32] = {0};
    response[1] = 3;
    memcpy(response + 2, "ABC", 3);
    assert(__wrap_read(3, packet, sizeof packet) == 3 && last[1] == 16);
    assert(!memcmp(packet, "ABC", 3) && !packet[3]);
    response[1] = 17;
    assert(__wrap_read(3, packet, sizeof packet) == -1 && errno == EPROTO);
    response[1] = 2;
    assert(__wrap_read(3, &c, 1) == -1 && errno == EPROTO);
    memset(response, 0, 32);
    response[1] = 1;
    assert(__wrap_write(6, "abc", 3) == 1);
    assert(last[0] == 23 && last[1] == 3 && !memcmp(last + 2, "abc", 3));
    memset(response, 0, 32);
    assert(__wrap_write(6, "x", 1) == -1 && errno == EAGAIN);
    assert(__wrap_write(8, "abc", 3) == 3 && last[0] == 17);
    struct pollfd f[3] = {{3, POLLIN, 0}, {6, POLLOUT, 0}, {88, POLLIN, 0}};
    response[1] = 1;
    response[2] = 1;
    assert(__wrap_poll(f, 3, 0) == 3);
    assert(f[0].revents == POLLIN && f[1].revents == POLLOUT &&
           f[2].revents == POLLNVAL);
    memset(response, 0, 32);
    const char *subscription = "set window_name\n";
    for (size_t i = 0; i < strlen(subscription); i++) {
        response[1] = 1;
        response[2] = subscription[i];
        assert(__wrap_read(8, &c, 1) == 1);
    }
    memset(response, 0, 32);
    assert(!signals);
    assert(__wrap_poll(NULL, 0, 0) == 0);
    assert(signals == 1);
    assert(__wrap_poll(NULL, 0, 0) == 0 && signals == 1);
    assert(__wrap_poll(NULL, 0, 3) == 0);
    struct pollfd peers[2] = {{7, POLLIN, 0}, {8, POLLIN | POLLOUT, 0}};
    response[3] = 3;
    response[4] = 1;
    assert(__wrap_write(8, "old", 3) == -1 && errno == EPROTO);
    response[4] = 0;
    assert(__wrap_write(8, "old", 3) == -1 && errno == EPIPE);
    assert(__wrap_read(8, &c, 1) == 0);
    assert(__wrap_poll(peers, 2, 0) == 1 && peers[1].revents == POLLHUP);
    assert(__wrap_accept(7, NULL, NULL) < 0 && errno == EAGAIN);
    memset(response, 0, 32);
    assert(__wrap_close(8) == 0 && last[0] == 27);
    assert(__wrap_close(8) < 0 && errno == EBADF);
    assert(__wrap_poll(peers, 1, 0) == 1 && peers[0].revents == POLLIN);
    assert(__wrap_accept(7, NULL, NULL) == 8);
    for (size_t i = 0; i < strlen(subscription); i++) {
        response[1] = 1;
        response[2] = subscription[i];
        assert(__wrap_read(8, &c, 1) == 1);
    }
    memset(response, 0, 32);
    assert(__wrap_poll(NULL, 0, 0) == 0 && signals == 2);
    response[3] = 3;
    assert(__wrap_poll(peers, 2, 0) < 0 && errno == EPROTO);
    response[3] = 2;
    assert(__wrap_poll(peers, 2, 0) == 1 && peers[1].revents == POLLHUP);
    memset(response, 0, 32);
    assert(__wrap_close(8) == 0 && last[0] == 27);
    assert(__wrap_accept(7, NULL, NULL) == 8);
    for (size_t i = 0; i < strlen(subscription); i++) {
        response[1] = 1;
        response[2] = subscription[i];
        assert(__wrap_read(8, &c, 1) == 1);
    }
    memset(response, 0, 32);
    assert(__wrap_poll(NULL, 0, 0) == 0 && signals == 3);
    response[3] = 2;
    assert(__wrap_poll(peers, 2, 0) < 0 && errno == EPROTO);
    assert(__wrap_close(8) == 0);
    assert(__wrap_accept(7, NULL, NULL) < 0 && errno == EAGAIN);
    assert(reads == writes);
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    strcpy(addr.sun_path, "/wrong");
    assert(!__wrap_evconnlistener_new_bind(NULL, NULL, NULL, 0, 0,
                                           (void *)&addr, sizeof addr));
    strcpy(addr.sun_path, "/private/FvwmMFL");
    assert(__wrap_evconnlistener_new_bind(NULL, NULL, NULL, 0, 0, (void *)&addr,
                                          sizeof addr));
    return 0;
}
