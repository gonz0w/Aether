/* SPDX-License-Identifier: BSD-2-Clause */
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include "runtime-storage.c"
int main(void)
{
    unsigned char *a = __wrap_malloc(80), *b = __wrap_calloc(30, 7);
    assert(a && b && !((uintptr_t)a & 15));
    for (int i = 0; i < 210; i++)
        assert(!b[i]);
    memset(a, 0x5a, 80);
    void *p = __wrap_realloc(a, 8192);
    assert(p);
    for (int i = 0; i < 80; i++)
        assert(((unsigned char *)p)[i] == 0x5a);
    __wrap_free(p);
    __wrap_free(b);
    assert(!__wrap_calloc(SIZE_MAX, 2));
    assert(!__wrap_malloc(HEAP_BYTES));
#ifdef AETHER_FIVE_WORKER_SERVER
    assert(HEAP_BYTES == 384U * 4096U);
    void *large = __wrap_malloc(1048576);
    void *setup = __wrap_malloc(16384);
    assert(large && setup);
    __wrap_free(setup);
    __wrap_free(large);
#else
    assert(HEAP_BYTES == 256U * 4096U);
#endif
    void *sentinel = (void *)1;
    assert(__wrap_posix_memalign(&sentinel, 3, 8) == EINVAL &&
           sentinel == (void *)1);
    assert(!__wrap_posix_memalign(&sentinel, 4096, 300) &&
           !((uintptr_t)sentinel & 4095));
    __wrap_free(sentinel);
    void *blocks[64];
    for (int i = 0; i < 64; i++) {
        blocks[i] = __wrap_malloc(4096);
        assert(blocks[i]);
    }
    for (int i = 0; i < 64; i += 2)
        __wrap_free(blocks[i]);
    for (int i = 0; i < 64; i += 2) {
        blocks[i] = __wrap_malloc(4000);
        assert(blocks[i]);
    }
    for (int i = 0; i < 64; i++)
        __wrap_free(blocks[i]);
    p = __wrap_malloc(1048576 - HEADER);
    assert(p);
    memset(p, 3, 1048576 - HEADER);
    assert(!__wrap_realloc(p, 1048576));
    assert(((unsigned char *)p)[0] == 3);
    __wrap_free(p);
    assert(first->free && first->bytes == HEAP_BYTES && !first->next);
}
