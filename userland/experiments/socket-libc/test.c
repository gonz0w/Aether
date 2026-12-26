/* SPDX-License-Identifier: BSD-2-Clause */
#include "socket-libc.h"
#include <assert.h>
#include <errno.h>
#include <string.h>
#include <time.h>
static struct aesp_context fixture;
static uint64_t clock_ns;
static unsigned yields, mode;
static int write_on_yield = -1;
static int test_now(uint64_t *ns)
{
    if (mode == 4)
        return -1;
    *ns = clock_ns;
    return 0;
}
static void test_yield(void)
{
    ++yields;
    if (mode == 1)
        clock_ns -= 1;
    else if (mode != 2)
        clock_ns += 500000;
    if (write_on_yield >= 0 && yields == 2)
        assert(write(write_on_yield, "t", 1) == 1);
}
static int host_now(uint64_t *ns)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t))
        return -1;
    *ns = (uint64_t)t.tv_sec * 1000000000 + (uint64_t)t.tv_nsec;
    return 0;
}
static void host_yield(void)
{
    struct timespec t = {.tv_sec = 0, .tv_nsec = 100000};
    (void)nanosleep(&t, NULL);
}
struct aesp_context *aesp_runtime(void) { return &fixture; }
extern int aesp_test_control(void *, unsigned);
int aesp_test_run(void *transport,
                  int (*dispatch)(void *, const struct aesp_request *,
                                  struct aesp_reply *))
{
    fixture = (struct aesp_context){
        .reserved = 7, .transport = transport, .call = dispatch};
    int fds[2] = {-10, -11};
    assert(socketpair(AF_UNIX, SOCK_STREAM, 0, fds) == -1 &&
           errno == EOPNOTSUPP);
    assert(socketpair(AF_INET, SOCK_STREAM | SOCK_NONBLOCK, 0, fds) == -1 &&
           errno == EAFNOSUPPORT);
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 1, fds) == -1 &&
           errno == EPROTONOSUPPORT);
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, NULL) == -1 &&
           errno == EFAULT);
    aesp_test_control(transport, 0);
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, fds) == -1 &&
           errno == EACCES);
    assert(fds[0] == -10 && fds[1] == -11);
    aesp_test_control(transport, 1);
    fixture.reserved = 0x7fff; /* Only one free FD. No owner allocation. */
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, fds) == -1 &&
           errno == EMFILE);
    assert(aesp_test_control(transport, 4));
    fixture.reserved = 0x107; /* Reserve stdio and another runtime's FD8. */
    errno = 123;
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0,
                      fds) == 0);
    assert(errno == 123 && fds[0] == 3 && fds[1] == 4);
    int a = fds[0], b = fds[1];
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, fds) == -1 &&
           errno == EBUSY);
    assert(fds[0] == a && fds[1] == b);
    unsigned char bytes[64];
    memset(bytes, 0x55, sizeof bytes);
    assert(read(a, bytes, sizeof bytes) == -1 && errno == EAGAIN &&
           bytes[0] == 0x55);
    assert(read(0, bytes, 1) == -1 && errno == EBADF);
    assert(close(8) == -1 && errno == EBADF);
    assert(read(-1, bytes, 1) == -1 && errno == EBADF);
    assert(write(a, NULL, 1) == -1 && errno == EFAULT);
    assert(read(a, NULL, 0) == 0);
    assert(fcntl(a, F_GETFL) == (O_RDWR | O_NONBLOCK));
    assert(fcntl(a, F_SETFL, O_RDWR) == -1 && errno == EOPNOTSUPP);
    assert(fcntl(a, F_SETFL, O_NONBLOCK) == 0);
    int alias = dup(a);
    assert(alias == 5 && fcntl(alias, F_GETFD) == 0);
    assert(fcntl(a, F_GETFD) == FD_CLOEXEC);
    assert(fcntl(alias, F_GETFL) == (O_RDWR | O_NONBLOCK));
    assert(fcntl(alias, F_SETFL, O_NONBLOCK) == 0);
    assert(fcntl(a, F_GETFL) == (O_RDWR | O_NONBLOCK));
    assert(fcntl(alias, F_SETFD, FD_CLOEXEC) == 0);
    assert(fcntl(a, F_SETFD, 0) == 0 && fcntl(alias, F_GETFD) == FD_CLOEXEC);
    assert(fcntl(a, F_SETFD, 2) == -1 && errno == EINVAL);
    int last = fcntl(b, F_DUPFD_CLOEXEC, 8);
    assert(last == 9 && fcntl(last, F_GETFD) == FD_CLOEXEC);
    assert(dup(a) == -1 && errno == EMFILE); /* Owner references exhausted. */
    assert(close(last) == 0);
    fixture.reserved = 0xffff;
    assert(dup(a) == -1 &&
           errno == EBADF); /* Reserved cannot be forged open. */
    fixture.reserved =
        0xffc7; /* All free slots reserved, existing 3/4/5 retained. */
    assert(dup(a) == -1 && errno == EMFILE);
    fixture.reserved = 0x107;
    aesp_test_control(transport, 2);
    assert(write(a, bytes, 1) == -1 && errno == EACCES);
    assert(read(b, bytes, 1) == -1 && errno == EACCES);
    assert(close(a) == -1 && errno == EACCES && fixture.slots[a].handle);
    aesp_test_control(transport, 3);
    assert(send(a, bytes, 1, 1) == -1 && errno == EOPNOTSUPP);
    assert(recv(b, bytes, 1, 1) == -1 && errno == EOPNOTSUPP);
    const char *immutable = "constant input";
    struct {
        unsigned char head, buffer[32], tail;
    } destination;
    destination.head = 0x42;
    destination.tail = 0x24;
    assert(write(a, immutable, 14) == 14);
    assert(read(b, destination.buffer, 32) == 14);
    assert(memcmp(destination.buffer, immutable, 14) == 0);
    assert(destination.head == 0x42 && destination.tail == 0x24);
    memset(destination.buffer, 0x66, 32);
    assert(write(a, immutable, 3) == 3);
    assert(read(b, destination.buffer, 32) == 3);
    for (int i = 3; i < 32; ++i)
        assert(destination.buffer[i] == 0x66);
    unsigned char payload[79], output[79];
    for (unsigned i = 0; i < 79; ++i)
        payload[i] = (unsigned char)i;
    for (unsigned direction = 0; direction < 2; ++direction) {
        int from = direction ? b : a, to = direction ? a : b;
        size_t written = 0, received = 0;
        assert(send(from, payload, 79, 0) == 16);
        assert(write(from, payload + 16, 63) == 16);
        assert(write(from, payload + 32, 47) == -1 && errno == EAGAIN);
        written = 32;
        while (received < 79) {
            ssize_t got = recv(to, output + received, 79 - received, 0);
            assert(got > 0 && got <= 16);
            received += (size_t)got;
            if (written < 79) {
                ssize_t sent = write(from, payload + written, 79 - written);
                assert(sent > 0 && sent <= 16);
                written += (size_t)sent;
            }
        }
        assert(written == 79 && memcmp(payload, output, 79) == 0);
    }
    uint64_t stale = fixture.slots[a].handle;
    assert(close(a) == 0);
    assert(write(alias, payload, 7) == 7);
    assert(close(alias) == 0);
    assert(read(b, bytes, sizeof bytes) == 7 && !memcmp(bytes, payload, 7));
    assert(read(b, bytes, 1) == 0);
    assert(write(b, bytes, 1) == -1 && errno == EPIPE);
    assert(close(b) == 0 && close(b) == -1 && errno == EBADF);
    assert(aesp_test_control(transport, 4));
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, fds) == 0);
    uint64_t current = fixture.slots[fds[0]].handle;
    assert(current != stale);
    fixture.slots[fds[0]].handle = stale;
    assert(write(fds[0], bytes, 1) == -1 && errno == EACCES);
    fixture.slots[fds[0]].handle = current;
    assert(read(fds[1], bytes, 1) == -1 && errno == EAGAIN);
    assert(close(fds[0]) == 0 && close(fds[1]) == 0);
    assert(aesp_test_control(transport, 4));
    for (int fd = 0; fd < 16; ++fd)
        assert(!fixture.slots[fd].handle);
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, fds) == 0);
    struct pollfd ready[3] = {
        {fds[0], POLLIN | POLLOUT, 0}, {-1, POLLIN, 123}, {15, POLLIN, 0}};
    assert(poll(ready, 3, 0) == 2 && ready[0].revents == POLLOUT &&
           ready[1].revents == 0 && ready[2].revents == POLLNVAL);
    assert(poll(ready, 1, 1) == -1 && errno == EOPNOTSUPP);
    struct iovec vec[3] = {{"ab", 2}, {NULL, 0}, {"cdef", 4}};
    assert(writev(fds[0], vec, 3) == 6);
    assert(aesp_readable_bytes(fds[1]) == 6);
    char gathered[8] = {0};
    assert(read(fds[1], gathered, 8) == 6 &&
           memcmp(gathered, "abcdef", 6) == 0);
    struct iovec longvec[2] = {{"0123456789", 10}, {"abcdefghij", 10}};
    assert(writev(fds[0], longvec, 2) == 16);
    assert(writev(fds[0], longvec, 2) == 16);
    ready[0] = (struct pollfd){fds[0], POLLOUT, 0};
    assert(poll(ready, 1, 0) == 0);
    assert(writev(fds[0], longvec, 2) == -1 && errno == EAGAIN);
    struct iovec badvec[2] = {{"z", 1}, {NULL, 1}};
    assert(writev(fds[0], badvec, 2) == -1 && errno == EFAULT);
    char drain[16];
    assert(read(fds[1], drain, 16) == 16 &&
           memcmp(drain, "0123456789abcdef", 16) == 0);
    assert(read(fds[1], drain, 16) == 16);
    assert(writev(fds[0], vec, -1) == -1 && errno == EINVAL);
    assert(close(fds[0]) == 0);
    ready[0] = (struct pollfd){fds[1], POLLIN, 0};
    assert(poll(ready, 1, 0) == 1 && ready[0].revents == (POLLIN | POLLHUP));
    assert(close(fds[1]) == 0);
    fixture.now = test_now;
    fixture.yield = test_yield;
    clock_ns = 0;
    yields = 0;
    mode = 0;
    assert(poll(NULL, 0, 1) == 0 && clock_ns == 1000000 && yields == 2);
    assert(poll(NULL, 0, -1) == -1 && errno == EOPNOTSUPP);
    assert(poll(NULL, 0, 101) == -1 && errno == EOPNOTSUPP);
    clock_ns = UINT64_MAX;
    assert(poll(NULL, 0, 1) == -1 && errno == EOVERFLOW);
    clock_ns = 1000000;
    mode = 1;
    assert(poll(NULL, 0, 1) == -1 && errno == EIO);
    mode = 2;
    assert(poll(NULL, 0, 1) == -1 && errno == EIO);
    mode = 4;
    assert(poll(NULL, 0, 1) == -1 && errno == EIO);
    mode = 0;
    clock_ns = 0;
    yields = 0;
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK, 0, fds) == 0);
    write_on_yield = fds[0];
    ready[0] = (struct pollfd){fds[1], POLLIN, 0};
    assert(poll(ready, 1, 10) == 1 && ready[0].revents == POLLIN &&
           clock_ns == 1000000);
    assert(recv(fds[1], drain, 16, 0) == 1 && drain[0] == 't');
    write_on_yield = -1;
    assert(close(fds[0]) == 0 && close(fds[1]) == 0);
    fixture.now = host_now;
    fixture.yield = host_yield;
    uint64_t before, after;
    assert(host_now(&before) == 0);
    assert(poll(NULL, 0, 2) == 0);
    assert(host_now(&after) == 0 && after >= before &&
           after - before >= 2000000);
    return 0;
}
