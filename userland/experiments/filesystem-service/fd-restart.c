/* SPDX-License-Identifier: BSD-2-Clause */
/* Diagnostic manager only. No path, executable or argv crosses this interface. */
#include "fd-fork-stage.h"
#include <stddef.h>
#include <string.h>
#include <unistd.h>

extern unsigned aether_runtime_live(void);
extern int aether_runtime_finish(void);
enum { RESERVE = 1, DATA, SEAL, REPLACE, READ, READY };
enum { LIMIT = 4096, FRAGMENT = 16 };

/* Private yield tag, no request or reply on the manager channel. */
void aether_restart_progress(unsigned step)
{
    struct aefd_startup *boot = &aefd_shell_fork_context()->boot;
    struct aefd_native *native = &boot->context.native;
    if (!step || step > 20 || boot->phase != 2 || boot->identity.slot != 1 ||
        boot->context.state != 1 || !boot->context.client.live ||
        aefd_native_enter(native))
        return;
    (void)native->call(native->context, 0x1fffe, 0x4656, step, 0, 0);
    aefd_native_leave(native);
}

static int request(unsigned op, unsigned offset, unsigned count,
                   const void *in, void *out)
{
    struct aefd_startup *boot = &aefd_shell_fork_context()->boot;
    struct aefd_native *native = &boot->context.native;
    unsigned char frame[32] = {0}, reply[32] = {0};
    uint32_t header[] = {0x5253, op, offset, count};
    if (boot->phase != 2 || boot->identity.slot != 1 ||
        boot->context.state != 1 || !boot->context.client.live ||
        count > FRAGMENT || aefd_native_enter(native))
        return -1;
    memcpy(frame, header, sizeof(header));
    if (in)
        memcpy(frame + 16, in, count);
    if (op == REPLACE) {
        /* Freeze is an application trap. An RPC waiting for a reply here
         * would deadlock with the owner waiting for the freeze token. */
        struct aefd_io io = aefd_native_io(native);
        size_t sent = 0;
        for (unsigned left = AEFD_IO_BUDGET; left && sent < sizeof(frame); --left) {
            size_t n = sizeof(frame) - sent;
            if (n > FRAGMENT)
                n = FRAGMENT;
            int64_t done = io.write(io.context, frame + sent, n);
            if (done > 0 && (size_t)done <= n)
                sent += (size_t)done;
            else if (done != -11 || io.wait(io.context, 1))
                return -1;
        }
        if (sent == sizeof(frame))
            (void)native->call(native->context, 0x23003, 0, 0, 0, 0);
        return -1;
    }
    int valid = !aefd_native_control(native, frame, reply);
    int32_t n;
    memcpy(&n, reply, sizeof(n));
    valid &= n >= 0 && (out ? (unsigned)n <= count : n == 0);
    for (unsigned i = 4; i < sizeof(reply); ++i)
        if (i < 16 || !out || i - 16 >= (unsigned)n)
            valid &= reply[i] == 0;
    if (valid && out)
        memcpy(out, reply + 16, (size_t)n);
    aefd_native_leave(native);
    return valid ? n : -1;
}

int aether_restart_reserve(void)
{
    return request(RESERVE, 0, 0, NULL, NULL);
}

int aether_restart_write(const void *data, size_t size)
{
    if (!data || !size || size > LIMIT)
        return -1;
    for (unsigned offset = 0; offset < size; offset += FRAGMENT) {
        unsigned count = size - offset > FRAGMENT ? FRAGMENT : size - offset;
        if (request(DATA, offset, count, (const char *)data + offset, NULL))
            return -1;
    }
    return request(SEAL, size, 0, NULL, NULL);
}

int aether_restart_read(void *data, size_t capacity)
{
    if (!data || capacity < LIMIT)
        return -1;
    unsigned offset = 0;
    for (;;) {
        unsigned char part[FRAGMENT];
        int n = request(READ, offset, FRAGMENT, NULL, part);
        if (n < 0 || (unsigned)n > LIMIT - offset)
            return -1;
        if (!n)
            return (int)offset;
        memcpy((char *)data + offset, part, n);
        offset += n;
    }
}

int aether_restart_ready(void)
{
    return request(READY, 0, 0, NULL, NULL);
}

_Noreturn void aether_restart_replace(void)
{
    /* Closing admission is irreversible. On success the waiting image is
     * replaced and never receives a response on its retired channel. */
    if (!aether_runtime_live() || (!aether_runtime_finish() && !aether_runtime_live()))
        (void)request(REPLACE, 0, 0, NULL, NULL);
    _exit(143);
}
