/* SPDX-License-Identifier: BSD-2-Clause */
/* Host-only installed Xtrans test. Keep filesystem and socket effects inside
 * the session adapter. Model the target's two transports and descriptor cap. */
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <stdio.h>
#include <errno.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/stat.h>
#include <unistd.h>
#include "fd-fork-stage.h"
static struct aefd_fork stage;
struct aefd_fork *aefd_shell_fork_context(void) { return &stage; }
int __real_stat(const char *p, struct stat *s) { abort(); }
int __real_lstat(const char *p, struct stat *s) { abort(); }
int __real_chmod(const char *p, mode_t m) { abort(); }
int __real_unlink(const char *p) { abort(); }
int64_t aefd_native_trap(void *ctx, uint64_t op, uint64_t fd, uint64_t addr,
                         uint64_t len, uint64_t flags)
{
    abort();
}
int __wrap_socket(int, int, int);
int __wrap_bind(int, const struct sockaddr *, socklen_t);
int __wrap_listen(int, int);
int __wrap_unlink(const char *);
int __wrap_getsockopt(int, int, int, void *, socklen_t *);
int __wrap_setsockopt(int, int, int, const void *, socklen_t);
int aether_desktop_socket_close(int);
#define socket __wrap_socket
#define bind __wrap_bind
#define listen __wrap_listen
#define unlink __wrap_unlink
#define getsockopt __wrap_getsockopt
#define setsockopt __wrap_setsockopt
#define close aether_desktop_socket_close
#define sysconf(k) 32
#define umask(m) 0
#define HAVE_ABSTRACT_SOCKETS
#define TRANS_SERVER
#define XSERV_t
#define UNIXCONN
#define HAVE_SOCKLEN_T
#define HAVE_STRLCPY
#define HAVE_STRLCAT
#define HAVE_GETUID
#include "transport.c"

extern void respond(void *, const unsigned char *, unsigned char *);
static unsigned char request[32], reply[32];
static unsigned sent, received, yields, commands, delay;
static int stall;
/* Delay each reply until the client yields. A live runtime reaper rules
 * out whole-domain waits, even after a request has taken effect. */
static int64_t channel(void *owner, uint64_t op, uint64_t cap, uint64_t addr,
                       uint64_t len, uint64_t flags)
{
    if (op == 0x1000e || op == 0x24003)
        return 0;
    if (op == 0x24004) {
        fprintf(stderr, "threaded channel wait rejected (-22)\n");
        return -22;
    }
    if (op == 0x1fffe) {
        assert(!cap && !addr && !len && !flags);
        ++yields;
        delay = 0;
        return 0;
    }
    assert(len == 16 && !flags);
    if (op == 0x24002) {
        assert(cap == 72 && sent < 32);
        if (delay)
            return -11;
        memcpy(request + sent, (void *)addr, len);
        sent += len;
        if (sent == 16)
            delay = 1;
        if (sent == 32) {
            static const unsigned ops[] = {1, 16, 2, 3};
            assert(commands < 4 && request[4] == ops[commands]);
            respond(owner, request, reply);
            ++commands;
            delay = 1;
        }
    } else {
        assert(op == 0x24001 && cap == 71 && sent == 32);
        if (delay || stall)
            return -11;
        memcpy((void *)addr, reply + received, len);
        received += len;
        if (received == 32)
            sent = received = 0;
    }
    return len;
}

int trace(void *owner, int exhaust)
{
    struct aefd_startup *boot = &stage.boot;
    boot->phase = 2;
    boot->context.state = boot->context.client.live = 1;
    assert(aefd_native_init(&boot->context.native, channel, owner, 71, 72,
                            (struct aefd_native_source[7]){0}, (unsigned[2]){0},
                            0));
    boot->context.client.io = aefd_native_io(&boot->context.native);
    stall = exhaust;
    int partial = 0, count = 0;
    XtransConnInfo *listeners = NULL;
    assert(!_XSERVTransNoListen("local") && !_XSERVTransNoListen("unix"));
    assert(!_XSERVTransListen("unix"));
    int status = _XSERVTransMakeAllCOTSServerListeners("0", &partial, &count,
                                                       &listeners);
    fprintf(stderr, "listeners=%d commands=%u yields=%u retired=%d\n", count,
            commands, yields, boot->context.native.retired);
    if (stall)
        return count == 0 && commands == 1 && yields == AEFD_IO_BUDGET + 1 &&
               boot->context.native.retired && !boot->context.client.live;
    if (status || count != 1 || partial || commands != 4 || yields != 8)
        return 0;
    _XSERVTransFreeConnInfo(listeners[0]);
    free(listeners);
    return 1;
}
