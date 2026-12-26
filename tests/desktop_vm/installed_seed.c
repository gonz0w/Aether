/* SPDX-License-Identifier: BSD-2-Clause */
/* Only the private writer engine includes this code, before serving clients. */
#include <sys/arc.h>
#include <time.h>
#include "pool-bulk-lifetime.h"
#include "desktop_chunks.h"

extern int uncompress(unsigned char *, unsigned long *, const unsigned char *,
                      unsigned long);
int aether_seed_desktop(spa_t *);

static const char dataset_name[] = "testpool_zstd/x86_64";
static unsigned char readback[4096];

static int retire_desktop(aether_zpl_view **view, int error,
                          const aether_zpl_write_result *r, size_t bytes)
{
    aether_zpl_close(view);
    dmu_buf_user_evict_wait();
    if (error)
        return error;
    if (!bytes)
        return aether_pool_namespace0_retire(0, r->txg, r->bytes_staged, r->state);
    return aether_pool_service_bytes_retire(0, r->txg, r->bytes_staged,
                                             r->state, bytes);
}

static int write_desktop_file(spa_t *spa, const struct desktop_file *image,
                              unsigned char *buffer, const struct timespec *now)
{
    aether_zpl_view *view = NULL;
    aether_zpl_node root = {0}, file = {0};
    aether_zpl_write_result result = {0};
    int error = aether_zpl_open_write(spa, dataset_name, &view);
    if (!error)
        error = aether_zpl_root(view, &root);
    if (!error)
        error = aether_zpl_create(view, root.object, root.generation,
            image->name, image->name_size, 1000, 1000,
            now->tv_sec, now->tv_nsec, &file, &result);
    error = retire_desktop(&view, error, &result, 0);
    if (error)
        return error;
    for (size_t offset = 0, i = 0; offset < image->size; ++i) {
        size_t length = image->size - offset;
        if (length > DESKTOP_CHUNK)
            length = DESKTOP_CHUNK;
        unsigned long actual = length;
        if (i >= image->count ||
            uncompress(buffer, &actual, image->chunks[i].bytes,
                       image->chunks[i].size) || actual != length)
            return EIO;
        error = aether_zpl_open_write(spa, dataset_name, &view);
        if (!error)
            error = aether_zpl_write(view, file.object, file.generation,
                offset, buffer, length, now->tv_sec, now->tv_nsec, &result);
        error = retire_desktop(&view, error, &result, length);
        if (error)
            return error;
        /* A read-only view rejects a writable SPA, even for readback. */
        error = aether_zpl_open_write(spa, dataset_name, &view);
        for (size_t pos = 0; !error && pos < length; pos += sizeof(readback)) {
            size_t got = 0, wanted = length - pos;
            if (wanted > sizeof(readback))
                wanted = sizeof(readback);
            error = aether_zpl_read(view, file.object, file.generation,
                offset + pos, readback, wanted, &got);
            if (!error && (got != wanted || memcmp(readback, buffer + pos, got)))
                error = EIO;
        }
        aether_zpl_close(&view);
        dmu_buf_user_evict_wait();
        if (error)
            return error;
        /* As in the installer, release evictable data after comparison.
         * The cold guest independently authenticates persisted contents. */
        arc_flush(spa, B_FALSE);
        offset += length;
    }
    return 0;
}

int aether_seed_desktop(spa_t *spa)
{
    struct timespec now;
    if (clock_gettime(CLOCK_REALTIME, &now) || now.tv_sec < 0)
        return EIO;
    unsigned char *buffer = kmem_alloc(DESKTOP_CHUNK, KM_SLEEP);
    if (!buffer)
        return ENOMEM;
    int error = 0;
    for (size_t i = 0; !error && i < sizeof(desktop_files) / sizeof(desktop_files[0]); ++i)
        error = write_desktop_file(spa, &desktop_files[i], buffer, &now);
    kmem_free(buffer, DESKTOP_CHUNK);
    return error;
}
