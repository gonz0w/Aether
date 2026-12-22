/* SPDX-License-Identifier: BSD-2-Clause */
#include "aether_desktop_socket.h"
#include "fd-fork-stage.h"
#include <errno.h>
#include <limits.h>
#include <string.h>

enum operation { LISTEN = 1, CONNECT, ACCEPT, SEND, RECEIVE, CLOSE };
enum { LISTENER = 1, CLIENT, SERVER };

static int fail(int error)
{
    errno = error;
    return -1;
}

/* Target and host fixture use the little-endian x86_64 wire layout.
 * The channel owner authenticates the process and the entire lifecycle.
 * Only a complete rejection is retryable. Do not replay uncertain effects. */
static int exchange(enum operation op, int handle, const void *input,
                    void *output, size_t count)
{
    int saved = errno;
    struct aefd_startup *boot = &aefd_shell_fork_context()->boot;
    struct aefd_native *native = &boot->context.native;
    if (boot->phase != 2 || boot->context.state != 1 ||
        !boot->context.client.live)
        return fail(EIO);
    unsigned char request[32] = {0}, reply[32] = {0};
    uint32_t header[4] = {0x534b, op, (uint32_t)handle, (uint32_t)count};
    memcpy(request, header, sizeof(header));
    if (input)
        memcpy(request + 16, input, count);
    int64_t entered = aefd_native_enter(native);
    if (entered)
        return fail(entered == -16 ? EBUSY : EIO);
    int valid = !aefd_native_control(native, request, reply);
    int32_t result;
    memcpy(&result, reply, sizeof(result));
    int expected = op == LISTEN ? LISTENER : op == CONNECT ? CLIENT :
                   op == ACCEPT ? SERVER : 0;
    if (result < 0)
        valid &= result >= -4095;
    else if (op == RECEIVE || op == SEND)
        valid &= (size_t)result <= count && (op != SEND || !count || result);
    else
        valid &= result == expected;
    for (unsigned i = 4; i < sizeof(reply); ++i)
        if (i < 16 || op != RECEIVE || result <= 0 || i - 16 >= (unsigned)result)
            valid &= reply[i] == 0;
    if (!valid)
        aefd_client_abort(&boot->context.client);
    else if (op == RECEIVE && result > 0)
        memcpy(output, reply + 16, (size_t)result);
    aefd_native_leave(native);
    if (!valid || result < 0)
        return fail(valid ? -result : EIO);
    errno = saved;
    return result;
}

static int named(enum operation op, const char *name)
{
    if (!name || strcmp(name, "/tmp/f"))
        return fail(EINVAL);
    return exchange(op, 0, name, NULL, 6);
}
int aether_socket_listen(const char *name) { return named(LISTEN, name); }
int aether_socket_connect(const char *name) { return named(CONNECT, name); }
int aether_socket_accept(int listener)
{
    if (listener != LISTENER)
        return fail(EBADF);
    return exchange(ACCEPT, listener, NULL, NULL, 0);
}
int aether_socket_close(int handle)
{
    if (handle < LISTENER || handle > SERVER)
        return fail(EBADF);
    return exchange(CLOSE, handle, NULL, NULL, 0);
}
static ssize_t transfer(enum operation op, int handle, const void *input,
                        void *output, size_t len)
{
    if (handle != CLIENT && handle != SERVER)
        return fail(EBADF);
    uintptr_t address = (uintptr_t)(input ? input : output);
    if (len > INT64_MAX)
        return fail(EINVAL);
    if (len && (!address || address > UINTPTR_MAX - len))
        return fail(EFAULT);
    return exchange(op, handle, input, output, len > 16 ? 16 : len);
}
ssize_t aether_socket_send(int handle, const void *data, size_t len)
{
    return transfer(SEND, handle, data, NULL, len);
}
ssize_t aether_socket_recv(int handle, void *data, size_t len)
{
    return transfer(RECEIVE, handle, NULL, data, len);
}
void aether_ipc_mark(unsigned char mark)
{
    uint64_t word = mark;
    (void)aefd_native_trap(NULL, 0x10001, 1, (uintptr_t)&word, sizeof(word), 0);
}
