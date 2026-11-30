/* SPDX-License-Identifier: BSD-2-Clause */
/* Appended to the pinned ARC translation unit. Independent atomic counters
 * neither lock nor allocate and never change ARC or allocation policy. */
#if defined(AETHER_FS_PACKAGE_IMPORT) && AETHER_PACKAGE_IMPORT_PHASE == 4
#include <stdint.h>
extern long aether_pool_failure_record_byte(unsigned);
static unsigned aether_import_memory_seen;

static uint16_t aether_import_memory_pages(uint64_t bytes, int round_up)
{
    uint64_t pages = bytes / 4096 + (round_up && bytes % 4096 != 0);
    return pages < UINT16_MAX ? (uint16_t)pages : UINT16_MAX;
}

static uint16_t aether_import_memory_ref_pages(const int64_t *values, unsigned count)
{
    uint64_t bytes = 0;
    for (unsigned i = 0; i < count; ++i) {
        if (values[i] < 0 || (uint64_t)values[i] > UINT64_MAX - bytes)
            return UINT16_MAX;
        bytes += (uint64_t)values[i];
    }
    return aether_import_memory_pages(bytes, 0);
}

static void aether_import_memory_put(unsigned char *out, uint16_t value)
{
    out[0] = (unsigned char)value;
    out[1] = (unsigned char)(value >> 8);
}

void aether_pool_import_memory_denial(void)
{
    if (__atomic_exchange_n(&aether_import_memory_seen, 1U, __ATOMIC_RELAXED))
        return;
    unsigned char record[15];
    for (unsigned i = 0; i < sizeof(record); ++i)
        record[i] = 255;
    record[0] = 0xdb;
    if (__atomic_load_n(&aether_import_arc_ready, __ATOMIC_ACQUIRE)) {
        int64_t lower = aggsum_lower_bound(&arc_sums.arcstat_size);
        uint64_t upper = aggsum_upper_bound(&arc_sums.arcstat_size);
        /* Negative lower bounds conservatively include zero actual bytes. */
        aether_import_memory_put(record + 1,
            aether_import_memory_pages(lower > 0 ? (uint64_t)lower : 0, 0));
        aether_import_memory_put(record + 3, aether_import_memory_pages(upper, 1));
        int64_t evictable[4] = {
            zfs_refcount_count(&arc_mru->arcs_esize[ARC_BUFC_DATA]),
            zfs_refcount_count(&arc_mru->arcs_esize[ARC_BUFC_METADATA]),
            zfs_refcount_count(&arc_mfu->arcs_esize[ARC_BUFC_DATA]),
            zfs_refcount_count(&arc_mfu->arcs_esize[ARC_BUFC_METADATA])
        };
        int64_t anonymous[2] = {
            zfs_refcount_count(&arc_anon->arcs_size[ARC_BUFC_DATA]),
            zfs_refcount_count(&arc_anon->arcs_size[ARC_BUFC_METADATA])
        };
        aether_import_memory_put(record + 5,
            aether_import_memory_ref_pages(evictable, 4));
        aether_import_memory_put(record + 7,
            aether_import_memory_ref_pages(anonymous, 2));
        aether_import_memory_put(record + 9, aether_import_memory_pages(
            __atomic_load_n(&arc_c, __ATOMIC_RELAXED), 0));
        aether_import_memory_put(record + 11, aether_import_memory_pages(
            __atomic_load_n(&arc_c_min, __ATOMIC_RELAXED), 0));
        aether_import_memory_put(record + 13, aether_import_memory_pages(
            __atomic_load_n(&arc_c_max, __ATOMIC_RELAXED), 0));
    }
    for (unsigned i = 0; i < sizeof(record); ++i)
        if (aether_pool_failure_record_byte(record[i]) != 8)
            break;
}
#endif
