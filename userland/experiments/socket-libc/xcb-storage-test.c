/* SPDX-License-Identifier: BSD-2-Clause */
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
void *__wrap_malloc(size_t);
void *__wrap_calloc(size_t, size_t);
void *__wrap_realloc(void *, size_t);
void __wrap_free(void *);
int aesp_storage_empty(void);
size_t aesp_storage_peak(void);
size_t aesp_storage_total(void);
int aesp_storage_failed(void);
static void repeated_replies(void)
{
    /* The pinned xcb_connect_to_fd holds 0x5228 bytes until disconnect. */
    unsigned char *connection = __wrap_calloc(1, 0x5228);
    assert(connection);
    memset(connection, 0x51, 0x5228);
    void *first = NULL;
    for (unsigned i = 0; i < 10000; ++i) {
        unsigned char *tree = __wrap_malloc(32);
        unsigned char *attrs = __wrap_malloc(44);
        assert(tree && attrs);
        if (!i)
            first = tree;
        assert(first == tree);
        memset(tree, 0x11, 32);
        memset(attrs, 0x22, 44);
        assert(tree[31] == 0x11);
        __wrap_free(tree);
        unsigned char *event = __wrap_calloc(1, 24);
        assert(event == first && event[0] == 0 && event[23] == 0);
        assert(attrs[0] == 0x22 && attrs[43] == 0x22);
        __wrap_free(attrs);
        __wrap_free(event);
    }
    assert(aesp_storage_total() > 40960 && aesp_storage_peak() < 22000);
    assert(!aesp_storage_failed() && !aesp_storage_empty());
    for (unsigned i = 0; i < 0x5228; ++i)
        assert(connection[i] == 0x51);
    /* Only the two adjacent holes together can satisfy this request. */
    void *a = __wrap_malloc(5000), *b = __wrap_malloc(5000);
    unsigned char *guard = __wrap_malloc(8000);
    assert(a && b && guard);
    memset(guard, 0x35, 8000);
    __wrap_free(b);
    __wrap_free(a);
    void *both = __wrap_malloc(9500);
    assert(both == a);
    memset(both, 0x17, 9500);
    assert(!__wrap_realloc(guard, 32768) && errno == ENOMEM);
    assert(aesp_storage_failed());
    for (unsigned i = 0; i < 8000; ++i)
        assert(guard[i] == 0x35);
    __wrap_free(connection);
    __wrap_free(guard);
    __wrap_free(both);
    assert(aesp_storage_empty() && aesp_storage_peak() <= 40960);
}
int main(void)
{
    repeated_replies();
    assert(aesp_storage_empty());
    assert(!__wrap_calloc(SIZE_MAX, 2) && errno == ENOMEM);
    unsigned char *p = __wrap_malloc(9);
    assert(p && (uintptr_t)p % _Alignof(max_align_t) == 0);
    memset(p, 17, 9);
    assert(!__wrap_realloc(p, SIZE_MAX) && errno == ENOMEM && p[8] == 17);
    unsigned char *q = __wrap_realloc(p, 128);
    assert(q && q[8] == 17);
    void *r = __wrap_malloc(32768);
    assert(r && !__wrap_malloc(10000) && errno == ENOMEM);
    __wrap_free(q);
    assert(!aesp_storage_empty());
    __wrap_free(r);
    assert(aesp_storage_empty());
    q = __wrap_calloc(3, 3);
    assert(q && q[0] == 0 && q[8] == 0);
    assert(!__wrap_realloc(q, 0) && aesp_storage_empty());
    return 0;
}
