/* SPDX-License-Identifier: BSD-2-Clause */
#include <errno.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#ifdef AETHER_FIVE_WORKER_SERVER
#define HEAP_BYTES (384U * 4096U)
#else
#define HEAP_BYTES (256U * 4096U)
#endif
#ifdef AETHER_HEAP_HOST_TEST
static _Alignas(16) unsigned char host_heap[HEAP_BYTES];
#define HEAP_BASE ((uintptr_t)host_heap)
#else
#define HEAP_BASE ((uintptr_t)0x04000000)
#endif
struct block {
    size_t bytes, requested;
    uintptr_t user;
    unsigned free;
    struct block *next;
};
#define HEADER ((sizeof(struct block) + 15U) & ~15U)
static struct block *first;
static void init(void)
{
    if (!first) {
        first = (struct block *)HEAP_BASE;
        *first = (struct block){.bytes = HEAP_BYTES, .free = 1};
    }
}
static struct block *find(void *p)
{
    for (struct block *b = first; b; b = b->next)
        if (!b->free && b->user == (uintptr_t)p)
            return b;
    __builtin_trap();
}
static void *allocate(size_t alignment, size_t n)
{
    if (!n)
        n = 1;
    if (alignment < 16)
        alignment = 16;
    if ((alignment & (alignment - 1)) || n > HEAP_BYTES ||
        alignment > HEAP_BYTES) {
        errno = ENOMEM;
        return NULL;
    }
    init();
    for (struct block *b = first; b; b = b->next) {
        if (!b->free)
            continue;
        uintptr_t user = ((uintptr_t)b + HEADER + alignment - 1) &
                         ~(uintptr_t)(alignment - 1);
        size_t used = (size_t)(user - (uintptr_t)b) + n;
        used = (used + 15U) & ~15U;
        if (used > b->bytes)
            continue;
        if (b->bytes - used >= HEADER + 16) {
            struct block *tail = (struct block *)((uintptr_t)b + used);
            *tail = (struct block){
                .bytes = b->bytes - used, .free = 1, .next = b->next};
            b->bytes = used;
            b->next = tail;
        }
        b->free = 0;
        b->user = user;
        b->requested = n;
        return (void *)user;
    }
#ifdef AETHER_DESKTOP_RUNTIME
    static int reported;
    if (!reported) {
        extern void aether_stage(unsigned);
        reported = 1;
        aether_stage(1024 + (unsigned)((n + 63) / 64));
    }
#endif
    errno = ENOMEM;
    return NULL;
}
void *__wrap_malloc(size_t n) { return allocate(16, n); }
void __wrap_free(void *p)
{
    if (!p)
        return;
    struct block *b = find(p);
    b->free = 1;
    b->user = 0;
    b->requested = 0;
    for (b = first; b && b->next;) {
        if (b->free && b->next->free) {
            b->bytes += b->next->bytes;
            b->next = b->next->next;
        } else
            b = b->next;
    }
}
void *__wrap_calloc(size_t n, size_t size)
{
    if (size && n > SIZE_MAX / size) {
        errno = ENOMEM;
        return NULL;
    }
    void *p = __wrap_malloc(n * size);
    return p ? memset(p, 0, n * size) : NULL;
}
void *__wrap_realloc(void *p, size_t n)
{
    if (!p)
        return __wrap_malloc(n);
    if (!n) {
        __wrap_free(p);
        return NULL;
    }
    struct block *b = find(p);
    if (n <= b->requested) {
        b->requested = n;
        return p;
    }
    void *q = __wrap_malloc(n);
    if (q) {
        memcpy(q, p, b->requested);
        __wrap_free(p);
    }
    return q;
}
void *__wrap_reallocarray(void *p, size_t n, size_t size)
{
    if (size && n > SIZE_MAX / size) {
        errno = ENOMEM;
        return NULL;
    }
    return __wrap_realloc(p, n * size);
}
int __wrap_posix_memalign(void **p, size_t alignment, size_t n)
{
    if (alignment < sizeof(void *) || alignment % sizeof(void *) ||
        (alignment & (alignment - 1)))
        return EINVAL;
    void *q = allocate(alignment, n);
    if (!q)
        return ENOMEM;
    *p = q;
    return 0;
}
void *__wrap_aligned_alloc(size_t alignment, size_t n)
{
    if (!alignment || (alignment & (alignment - 1)) || n % alignment) {
        errno = EINVAL;
        return NULL;
    }
    return allocate(alignment, n);
}
/* musl's stdio and startup can use its internal allocator names. */
void *__wrap___libc_malloc(size_t n) { return __wrap_malloc(n); }
void *__wrap___libc_malloc_impl(size_t n) { return __wrap_malloc(n); }
void *__wrap___libc_calloc(size_t n, size_t size)
{
    return __wrap_calloc(n, size);
}
void *__wrap___libc_realloc(void *p, size_t n) { return __wrap_realloc(p, n); }
void __wrap___libc_free(void *p) { __wrap_free(p); }
