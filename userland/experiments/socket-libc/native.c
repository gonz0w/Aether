/* SPDX-License-Identifier: BSD-2-Clause */
#include "wire.h"
#include "../../../user/native-memory/adapter.h"
#include <sys/auxv.h>
static struct aesp_context runtime;
static struct aesp_wire wire;
static unsigned long reader, writer;
/* The entry shim captures the caller-bound grant before libc startup uses R12.
 */
unsigned long aesp_clock_token;
static int monotonic(uint64_t *nanoseconds)
{
    long value = memtrap(0x28013, aesp_clock_token, 0, 0, 0);
    if (value < 0)
        return -1;
    *nanoseconds = (uint64_t)value;
    return 0;
}
static void cooperate(void) { (void)memtrap(0x1fffe, 0, 0, 0, 0); }
static int move(unsigned long cap, unsigned char b[32], int output)
{
    unsigned done = 0;
    for (unsigned attempts = 0; attempts < 100000 && done < 32; ++attempts) {
        long n = memtrap(output ? 0x24002 : 0x24001, cap, (uintptr_t)(b + done),
                         32 - done, 0);
        if (n == -11) {
            memtrap(0x1fffe, 0, 0, 0, 0);
            continue;
        }
        if (n <= 0 || n > (long)(32 - done))
            return 0;
        done += (unsigned)n;
    }
    return done == 32;
}
static int exchange(void *unused, unsigned char b[32])
{
    (void)unused;
    return move(writer, b, 1) && move(reader, b, 0);
}
/* Single process, one synchronous call, no signal callbacks or threads. */
struct aesp_context *aesp_runtime(void)
{
    if (!runtime.call) {
        reader = getauxval(0xa001);
        writer = getauxval(0xa002);
        if (!reader || !writer)
            return 0;
        wire.exchange = exchange;
        runtime.reserved = 7;
        runtime.transport = &wire;
        runtime.call = aesp_wire_call;
        runtime.now = monotonic;
        runtime.yield = cooperate;
    }
    return &runtime;
}
/* The trial reserves standard descriptors and exposes no general SDK I/O. */
long __aether_io(unsigned long op, unsigned long a, unsigned long b,
                 unsigned long c)
{
#ifdef AESP_XTRANS_RUNTIME
    extern long aesp_os_io(unsigned long, unsigned long, unsigned long,
                           unsigned long);
    return aesp_os_io(op, a, b, c);
#else
    (void)op;
    (void)a;
    (void)b;
    (void)c;
    return -38;
#endif
}

/* Completion is interpreted only by the selected drawing supervisor. */
int aesp_complete(void)
{
    unsigned char frame[32] = {15};
    if (!aesp_runtime() || !exchange(0, frame))
        return -1;
    for (unsigned i = 0; i < 32; ++i)
        if (frame[i])
            return -1;
    return 0;
}
