/* SPDX-License-Identifier: BSD-2-Clause */
/* One bounded connection per worker. No memory capability or shared heap.
 * The region is released wholesale when the final allocation is freed. */
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
typedef union {
    max_align_t alignment;
    struct {
        uint32_t length; /* Requested bytes, zero for a free block. */
        uint32_t span;   /* Aligned units including this header. */
    };
} header;
static header region[40960 / sizeof(header)];
static size_t used, live;

int aesp_storage_empty(void) { return used == 0 && live == 0; }
/* Keep the connection alive while recycling short-lived X11 replies. There
 * are no threads here. All metadata stays inside the fixed arena. */
static size_t peak, cumulative;
static int exhausted;
size_t aesp_storage_peak(void) { return peak; }
size_t aesp_storage_total(void) { return cumulative; }
int aesp_storage_failed(void) { return exhausted; }

void *__wrap_malloc(size_t n)
{
    const size_t units = sizeof region / sizeof(header);
    if (!n)
        n = 1;
    if (n > sizeof region - sizeof(header))
        goto full;
    size_t need = 1 + (n + sizeof(header) - 1) / sizeof(header);
    if (!live) {
        region[0].length = 0;
        region[0].span = units;
    }
    for (size_t i = 0; i < units; i += region[i].span) {
        header *h = region + i;
        if (h->length)
            continue;
        /* Merge adjacent free spans on demand, then split only if a
         * complete header and at least one payload unit would remain. */
        while (i + h->span < units && !region[i + h->span].length)
            h->span += region[i + h->span].span;
        if (h->span < need)
            continue;
        if (h->span - need >= 2) {
            h[need].length = 0;
            h[need].span = h->span - need;
            h->span = need;
        }
        h->length = n;
        ++live;
        used += h->span;
        if (peak < used * sizeof(header))
            peak = used * sizeof(header);
        /* Count what the original bump allocator would have charged. */
        size_t bytes = need * sizeof(header);
        cumulative = bytes > SIZE_MAX - cumulative ? SIZE_MAX : cumulative + bytes;
        return h + 1;
    }
full:
    exhausted = 1;
    errno = ENOMEM;
    return NULL;
}
void __wrap_free(void *p)
{
    if (!p)
        return;
    header *h = (header *)p - 1;
    if (!live || !h->length)
        __builtin_trap();
    h->length = 0;
    used -= h->span;
    --live;
}
void *__wrap_calloc(size_t n, size_t size)
{
    if (size && n > SIZE_MAX / size) {
        exhausted = 1;
        errno = ENOMEM;
        return NULL;
    }
    void *p = __wrap_malloc(n * size);
    return p ? memset(p, 0, n * size) : NULL;
}
void *__wrap_realloc(void *p, size_t size)
{
    if (!p)
        return __wrap_malloc(size);
    if (!size) {
        __wrap_free(p);
        return NULL;
    }
    size_t old = ((header *)p)[-1].length;
    void *next = __wrap_malloc(size);
    if (next) {
        memcpy(next, p, old < size ? old : size);
        __wrap_free(p);
    }
    return next;
}
