/* SPDX-License-Identifier: BSD-2-Clause */
#include "aether_desktop_socket.h"
#include "fd-fork-stage.h"
#include <assert.h>
#include <errno.h>
#include <string.h>

static struct aefd_fork stage;
static int calls, busy, transport, dirty;
static int32_t result;
static unsigned char captured[32];

struct aefd_fork *aefd_shell_fork_context(void) { return &stage; }
int64_t aefd_native_enter(struct aefd_native *n)
{
    assert(n == &stage.boot.context.native);
    if (busy)
        return -16;
    busy = 1;
    return 0;
}
void aefd_native_leave(struct aefd_native *n)
{
    assert(busy && n == &stage.boot.context.native);
    busy = 0;
}
void aefd_client_abort(struct aefd_client *client) { client->live = 0; }
int64_t aefd_native_trap(void *ctx, uint64_t op, uint64_t fd, uint64_t addr,
                         uint64_t len, uint64_t flags)
{
    assert(!ctx && op == 0x10001 && fd == 1 && len == 8 && !flags);
    assert(*(uint64_t *)(uintptr_t)addr == 161);
    return 8;
}
int64_t aefd_native_control(struct aefd_native *n, const unsigned char req[32],
                            unsigned char reply[32])
{
    assert(busy && n == &stage.boot.context.native);
    ++calls;
    memcpy(captured, req, 32);
    memcpy(reply, &result, 4);
    if (req[4] == 5 && result == 2)
        memcpy(reply + 16, "ok", 2);
    reply[31] = dirty;
    return transport;
}
int main(void)
{
    char data[24] = "abcdefghijklmnopqrstuvw";
    aether_ipc_mark(161);
    assert(aether_socket_connect("/tmp/f") == -1 && errno == EIO);
    stage.boot.phase = 2;
    stage.boot.context.state = stage.boot.context.client.live = 1;
    assert(aether_socket_listen("/tmp/ff") == -1 && errno == EINVAL);
    assert(aether_socket_accept(2) == -1 && errno == EBADF);
    assert(aether_socket_recv(2, NULL, 1) == -1 && errno == EFAULT);
    busy = 1;
    assert(aether_socket_connect("/tmp/f") == -1 && errno == EBUSY && !calls);
    busy = 0;
    result = -11;
    assert(aether_socket_connect("/tmp/f") == -1 && errno == 11);
    result = 2;
    assert(aether_socket_connect("/tmp/f") == 2 && errno == 11);
    uint32_t header[] = {0x534b, 2, 0, 6};
    assert(!memcmp(captured, header, 16) && !memcmp(captured + 16, "/tmp/f", 7));
    result = 5;
    assert(aether_socket_send(2, data, 24) == 5 && captured[12] == 16);
    assert(!memcmp(captured + 16, data, 16));
    result = 2;
    assert(aether_socket_recv(3, data, 3) == 2 && !memcmp(data, "okc", 3));
    result = 0;
    assert(!aether_socket_recv(3, data, 1));
    assert(!aether_socket_close(3));
    for (int i = 0; i < 4; ++i) {
        int before = calls;
        stage.boot.context.client.live = 1;
        transport = i == 0 ? -5 : 0;
        dirty = i == 1;
        result = i == 2 ? 4 : i == 3 ? -5000 : 2;
        assert(aether_socket_recv(2, data, 3) == -1 && errno == EIO);
        assert(!busy && !stage.boot.context.client.live);
        assert(aether_socket_close(2) == -1 && calls == before + 1);
    }
    return 0;
}
