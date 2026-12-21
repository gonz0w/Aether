/* SPDX-License-Identifier: BSD-2-Clause */
#include "runtime.h"
#include "adapter.h"
#include <errno.h>
#include <pthread.h>
#include <sys/auxv.h>
#include <stdint.h>
#include <string.h>

static _Thread_local volatile unsigned cookie = 37;
static pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t condition = PTHREAD_COND_INITIALIZER;
static unsigned ready, released;
static unsigned failed;

static _Noreturn void fail(unsigned char stage)
{
    unsigned char bytes[8] = {stage};
    memtrap(0x10001, 1, (uintptr_t)bytes, sizeof bytes, 0);
    memtrap(0x1003c, stage, 0, 0, 0);
    __builtin_trap();
}
static void check(int ok)
{
    if (!ok)
        fail(221);
}
static void *worker(void *argument)
{
    unsigned id = (unsigned)(uintptr_t)argument;
    if (cookie != 37)
        __atomic_store_n(&failed, 1, __ATOMIC_SEQ_CST);
    cookie = 100 + id;
    if (pthread_mutex_lock(&mutex))
        fail(222);
    ++ready;
    if (pthread_cond_broadcast(&condition))
        fail(222);
    while (!released)
        if (pthread_cond_wait(&condition, &mutex))
            fail(222);
    if (pthread_mutex_unlock(&mutex))
        fail(222);
    if (cookie != 100 + id)
        __atomic_store_n(&failed, 1, __ATOMIC_SEQ_CST);
    return (void *)(uintptr_t)(id + 41);
}
int main(int argc, char **argv)
{
    check(argc == 1 && !strcmp(argv[0], "thread"));
    if (cookie != 37 || aether_runtime_init() != 0)
        fail(223);
    unsigned long memory = getauxval(0xa000);
    long before = memtrap(0x22000, memory, 0, 0, 0);
    if (before <= 0)
        fail(224);
    /* Failure must leave the join registry and caller's handle untouched. */
    unsigned long bytes_held = (unsigned long)before * 4096;
    long hold = memtrap(0x22001, memory, bytes_held, 0, 0);
    pthread_t denied = 0;
    if (hold < 0 || pthread_create(&denied, 0, worker, 0) != EAGAIN || denied ||
        aether_runtime_live() || aether_runtime_admissions())
        fail(225);
    if (memtrap(0x22003, memory, hold, bytes_held, 0) ||
        memtrap(0x22000, memory, 0, 0, 0) != before)
        fail(226);
    pthread_attr_t attr;
    if (pthread_attr_init(&attr) ||
        pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED) ||
        pthread_create(&denied, &attr, worker, 0) != ENOTSUP || denied ||
        pthread_attr_destroy(&attr))
        fail(227);
    for (unsigned wave = 0; wave < 2; ++wave) {
        pthread_t threads[2];
        unsigned count = wave ? 1 : 2;
        check(pthread_mutex_lock(&mutex) == 0);
        ready = released = 0;
        check(pthread_mutex_unlock(&mutex) == 0);
        for (unsigned i = 0; i < count; ++i)
            if (pthread_create(&threads[i], 0, worker,
                               (void *)(uintptr_t)(wave * 2 + i)))
                fail(228 + i);
        check(pthread_mutex_lock(&mutex) == 0);
        while (ready != count)
            check(pthread_cond_wait(&condition, &mutex) == 0);
        check(cookie == 37 && !__atomic_load_n(&failed, __ATOMIC_SEQ_CST));
        released = 1;
        check(pthread_cond_broadcast(&condition) == 0);
        check(pthread_mutex_unlock(&mutex) == 0);
        for (unsigned i = count; i-- > 0;) {
            void *value = 0;
            if (pthread_join(threads[i], &value))
                fail(230 + i);
            check(value == (void *)(uintptr_t)(wave * 2 + i + 41));
        }
        if (aether_runtime_live() ||
            memtrap(0x22000, memory, 0, 0, 0) != before)
            fail(232);
    }
    check(aether_runtime_admissions() == 3 && aether_runtime_finish() == 0);
    unsigned char bytes[8] = {151};
    check(memtrap(0x10001, 1, (uintptr_t)bytes, sizeof bytes, 0) == 8);
    memtrap(0x1003c, 0, 0, 0, 0);
    __builtin_trap();
}
