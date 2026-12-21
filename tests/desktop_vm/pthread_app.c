/* SPDX-License-Identifier: BSD-2-Clause */
#include "adapter.h"
#include "runtime.h"
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <string.h>
#include <sys/auxv.h>

static _Thread_local volatile unsigned cookie = 37;
static pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t condition = PTHREAD_COND_INITIALIZER;
static unsigned ready, released;
static unsigned failed;
static unsigned destructors, exited_tid;
static pthread_key_t key;
static void destructor(void *value)
{
    if (value != (void *)(uintptr_t)cookie)
        __atomic_store_n(&failed, 1, __ATOMIC_SEQ_CST);
    __atomic_add_fetch(&destructors, 1, __ATOMIC_SEQ_CST);
}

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
    if (pthread_setspecific(key, (void *)(uintptr_t)cookie) ||
        pthread_getspecific(key) != (void *)(uintptr_t)cookie)
        fail(222);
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
static void *detached_worker(void *argument)
{
    unsigned id = (unsigned)(uintptr_t)argument;
    if (id == 5) {
        __atomic_store_n(&exited_tid,
                         (unsigned)memtrap(0x28007, getauxval(0xa006), 0, 0, 0),
                         __ATOMIC_SEQ_CST);
        /* This worker returns immediately so detach can test the exit race. */
        cookie = 105;
        if (pthread_setspecific(key, (void *)(uintptr_t)cookie))
            fail(233);
        return 0;
    }
    return worker(argument);
}
static void settled(unsigned long memory, long baseline)
{
    for (unsigned i = 0; i < 1000000; ++i) {
        if (aether_runtime_live() == 1 &&
            memtrap(0x22000, memory, 0, 0, 0) == baseline)
            return;
        memtrap(0x1fffe, 0, 0, 0, 0);
    }
    fail(234);
}
int main(int argc, char **argv)
{
    check(argc == 1 && !strcmp(argv[0], "thread"));
#ifdef AETHER_OWNER_BOOTSTRAP
    unsigned char startup[304];
    unsigned offset = 0;
    unsigned long reader = getauxval(0xa001);
    for (unsigned attempt = 0; offset < sizeof startup && attempt < 1000000;
         ++attempt) {
        /* Native channel requests are capped at 256 bytes, including the
         * first read of the 304-byte descriptor bootstrap. */
        unsigned length = sizeof startup - offset;
        if (length > 256)
            length = 256;
        long count = memtrap(0x24001, reader, (uintptr_t)(startup + offset),
                             length, 0);
        if (count == -EAGAIN) {
            check(memtrap(0x24004, reader, 0, 0, 0) == 0);
            continue;
        }
        check(count > 0 && (unsigned long)count <= length);
        offset += (unsigned)count;
    }
    check(offset == sizeof startup && !memcmp(startup, "AEFDB001", 8));
    check(memtrap(0x20004, 0, 0, 0, 0) == 0);
#endif
    if (cookie != 37 || aether_runtime_init() != 0)
        fail(223);
    check(aether_runtime_live() == 1 && aether_runtime_admissions() == 1);
    check(pthread_key_create(&key, destructor) == 0);
    unsigned long memory = getauxval(0xa000);
    long before = memtrap(0x22000, memory, 0, 0, 0);
    if (before <= 0)
        fail(224);
    /* Failure must leave the join registry and caller's handle untouched. */
    unsigned long bytes_held = (unsigned long)before * 4096;
    long hold = memtrap(0x22001, memory, bytes_held, 0, 0);
    pthread_t denied = 0;
    if (hold < 0 || pthread_create(&denied, 0, worker, 0) != EAGAIN || denied ||
        aether_runtime_live() != 1 || aether_runtime_admissions() != 1)
        fail(225);
    if (memtrap(0x22003, memory, hold, bytes_held, 0) ||
        memtrap(0x22000, memory, 0, 0, 0) != before)
        fail(226);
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
        if (aether_runtime_live() != 1 ||
            memtrap(0x22000, memory, 0, 0, 0) != before)
            fail(232);
    }
    for (unsigned mode = 0; mode < 3; ++mode) {
        pthread_t thread;
        pthread_attr_t attr;
        check(pthread_attr_init(&attr) == 0);
        if (!mode)
            check(pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED) ==
                  0);
        check(pthread_mutex_lock(&mutex) == 0);
        ready = released = 0;
        check(pthread_mutex_unlock(&mutex) == 0);
        check(pthread_create(&thread, &attr, detached_worker,
                             (void *)(uintptr_t)(mode + 3)) == 0);
        check(pthread_attr_destroy(&attr) == 0);
        if (mode == 2) {
            unsigned tid = 0;
            for (unsigned i = 0; i < 1000000; ++i) {
                tid = __atomic_load_n(&exited_tid, __ATOMIC_SEQ_CST);
                if (tid && memtrap(0x2800b, getauxval(0xa006), tid, 0, 0) == 1)
                    break;
                memtrap(0x1fffe, 0, 0, 0, 0);
            }
            check(tid && memtrap(0x2800b, getauxval(0xa006), tid, 0, 0) == 1);
            check(pthread_detach(thread) == 0);
        } else {
            check(pthread_mutex_lock(&mutex) == 0);
            while (!ready)
                check(pthread_cond_wait(&condition, &mutex) == 0);
            if (mode)
                check(pthread_detach(thread) == 0);
            check(pthread_join(thread, 0) == EINVAL);
            check(pthread_detach(thread) == EINVAL);
            released = 1;
            check(pthread_cond_broadcast(&condition) == 0);
            check(pthread_mutex_unlock(&mutex) == 0);
        }
        settled(memory, before);
    }
    check(!__atomic_load_n(&failed, __ATOMIC_SEQ_CST));
    check(__atomic_load_n(&destructors, __ATOMIC_SEQ_CST) == 6);
    check(pthread_key_delete(key) == 0);
    check(aether_runtime_admissions() == 7 && aether_runtime_finish() == 0);
    check(aether_runtime_live() == 0);
    unsigned char bytes[8] = {151};
    check(memtrap(0x10001, 1, (uintptr_t)bytes, sizeof bytes, 0) == 8);
    memtrap(0x1003c, 0, 0, 0, 0);
    __builtin_trap();
}
