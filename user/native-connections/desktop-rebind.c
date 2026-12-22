/* SPDX-License-Identifier: BSD-2-Clause */
/* The single-threaded desktop fork has one more grant than rebind.c.
 * Leave the session-runtime witness and its pinned layout unchanged. */
#include <stddef.h>
#include <stdint.h>
#ifdef AEFD_DESKTOP_HOST_TEST
extern size_t *desktop_test_auxv;
#define AUXV desktop_test_auxv
long memtrap(unsigned long, unsigned long, unsigned long, unsigned long,
             unsigned long);
#else
#include "pthread_impl.h"
#include "../native-memory/adapter.h"
#define AUXV libc.auxv
#endif

int copy_rebind(unsigned long memory, unsigned long reader,
                unsigned long writer, unsigned long *input,
                unsigned long *output, unsigned long thread)
{
    long pid = memtrap(0x10027, 0, 0, 0, 0);
    long parent = memtrap(0x1006e, 0, 0, 0, 0);
    if (pid <= 0 || parent <= 0 || pid == parent)
        return 0;
#ifndef AEFD_DESKTOP_HOST_TEST
    pthread_t self = __pthread_self();
    if (self->tid != parent || libc.threaded || libc.threads_minus_1 ||
        libc.need_locks || __thread_list_lock ||
        self->next != self || self->prev != self)
        return 0;
#endif
    /* kernel/native_launch.zig appendAuxiliary emits twelve standard
     * entries, memory, reader, writer, thread and AT_NULL. This profile
     * never carries a separate application startup binding. */
    const size_t tags[] = {0xa000, 0xa001, 0xa002, 0xa006};
    size_t *slots[4] = {0};
    for (unsigned i = 0; i < 16; ++i) {
        size_t *pair = AUXV + 2 * i;
        if (!pair[0])
            return 0;
        for (unsigned j = 0; j < 4; ++j) {
            if (pair[0] == tags[j]) {
                if (slots[j])
                    return 0;
                slots[j] = pair + 1;
            }
        }
    }
    if (AUXV[32] || AUXV[33] || !slots[0] || !slots[1] || !slots[2] ||
        !slots[3] || *slots[1] != *input || *slots[2] != *output ||
        memory == *slots[0] || reader == writer || thread == *slots[3] ||
        memtrap(0x22000, memory, 0, 0, 0) < 0 ||
        memtrap(0x24001, reader, 0, 0, 0) || memtrap(0x24002, writer, 0, 0, 0) ||
        memtrap(0x28007, thread, 0, 0, 0) != pid)
        return 0;
    *slots[0] = memory;
    *slots[1] = *input = reader;
    *slots[2] = *output = writer;
    *slots[3] = thread;
    /* musl __post_Fork owns TID and thread-list repair. */
    return 1;
}
