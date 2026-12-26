/* SPDX-License-Identifier: BSD-2-Clause */
/* Closed four-program import. No client supplies a path or a write buffer. */
#include <sys/arc.h>
#include <sys/sha2.h>
#include <time.h>

struct package_node {
    const char *name;
    size_t parent, mode, size, links;
    unsigned char digest[32];
    const struct desktop_chunk *chunks;
    size_t count;
};
#include "desktop_tree.h"

static const char desktop_dataset[] = "testpool_zstd/x86_64";
static aether_zpl_node nodes[DESKTOP_COUNT + 1];
static int admitted;

static int desktop_verify(aether_zpl_view *view, size_t index)
{
    const struct package_node *entry = &desktop_tree[index - 1];
    const aether_zpl_node *parent = &nodes[entry->parent];
    aether_zpl_node *node = &nodes[index];
    int error = desktop_lookup(view, parent->object, parent->generation,
        (const unsigned char *)entry->name, strlen(entry->name), node);
    if (error)
        return error;
    struct mutation_node actual = {0};
    error = mutation_load(view, node->object, node->generation, S_ISDIR(entry->mode), &actual);
    if (!error && (node->mode != entry->mode || node->size != entry->size ||
                   actual.links != entry->links || actual.parent != parent->object))
        error = EIO;
    if (!error)
        error = import_checked_node(view, &actual);
    mutation_release(&actual);
    if (error || S_ISDIR(entry->mode))
        return error;

    static unsigned char data[4096];
    SHA2_CTX hash;
    SHA2Init(SHA256, &hash);
    for (size_t offset = 0; offset < node->size;) {
        size_t n = node->size - offset, got = 0;
        if (n > sizeof(data))
            n = sizeof(data);
        error = aether_zpl_read(view, node->object, node->generation, offset, data, n, &got);
        if (error || got != n)
            return EIO;
        SHA2Update(&hash, data, n);
        offset += n;
    }
    unsigned char digest[32];
    SHA2Final(digest, &hash);
    return memcmp(digest, entry->digest, sizeof(digest)) ? EIO : 0;
}

/* Keep AF07's fixed single-component launch queries. Only a verified root
 * and the matching object generation may resolve an executable. */
int aether_zpl_lookup(aether_zpl_view *view, uint64_t directory, uint64_t generation,
                      const unsigned char *name, size_t length, aether_zpl_node *out)
{
    if (!admitted || !view || !name || !out)
        return EACCES;
    if (directory == nodes[0].object && generation == nodes[0].generation) {
        for (size_t i = 0; i < sizeof(launch_indices) / sizeof(launch_indices[0]); ++i) {
            size_t index = launch_indices[i];
            const struct package_node *entry = &desktop_tree[index - 1];
            if (length != strlen(entry->name) || memcmp(name, entry->name, length))
                continue;
            const aether_zpl_node *parent = &nodes[entry->parent];
            int error = desktop_lookup(view, parent->object, parent->generation, name, length, out);
            if (!error && (out->object != nodes[index].object ||
                           out->generation != nodes[index].generation ||
                           out->size != entry->size || out->mode != entry->mode))
                error = ESTALE;
            return error;
        }
    }
    return desktop_lookup(view, directory, generation, name, length, out);
}

#ifndef DESKTOP_COLD
#include "pool-bulk-lifetime.h"
#include <unistd.h>
/* Pinned OpenZFS zstd symbols. Its default malloc is disabled. */
extern void *zfs_ZSTD_initStaticDCtx(void *, size_t);
extern size_t zfs_ZSTD_decompressDCtx(void *, void *, size_t, const void *, size_t);

static int desktop_unpack(const struct desktop_chunk *chunk, unsigned char *buffer, size_t n)
{
    void *ctx = zfs_ZSTD_initStaticDCtx(buffer + DESKTOP_CHUNK, DESKTOP_BUFFER - DESKTOP_CHUNK);
    if (!ctx || !n || n > DESKTOP_CHUNK ||
        zfs_ZSTD_decompressDCtx(ctx, buffer, n, chunk->bytes, chunk->size) != n)
        return EIO;
    return 0;
}

static int desktop_create(spa_t *spa, size_t index, unsigned char *buffer,
                          const struct timespec *now)
{
    const struct package_node *entry = &desktop_tree[index - 1];
    const aether_zpl_node *parent = &nodes[entry->parent];
    aether_zpl_node *node = &nodes[index];
    aether_zpl_view *view = NULL;
    aether_zpl_write_result result = {0};
#ifdef DESKTOP_INITIAL_MAX
    /* One file, one sync. No second mutation or buffer reuse before retirement. */
    if (S_ISREG(entry->mode) && entry->size && entry->size <= DESKTOP_INITIAL_MAX) {
        if (entry->count != 1 || !entry->chunks ||
            desktop_unpack(entry->chunks, buffer, entry->size))
            return EIO;
        int error = aether_zpl_open_write(spa, desktop_dataset, &view);
        if (!error)
            error = desktop_create_data(view, parent->object, parent->generation,
                (const unsigned char *)entry->name, strlen(entry->name),
                1000, 1000, now->tv_sec, now->tv_nsec, node, &result,
                entry->mode & 0777, buffer, entry->size);
        aether_zpl_close(&view);
        dmu_buf_user_evict_wait();
        if (!error)
            error = aether_pool_service_bytes_retire(0, result.txg, result.bytes_staged,
                                                     result.state, entry->size);
        if (!error)
            arc_flush(spa, B_FALSE);
        return error;
    }
#endif
    int error = aether_zpl_open_write(spa, desktop_dataset, &view);
    if (!error && S_ISDIR(entry->mode))
        error = aether_zpl_mkdir(view, parent->object, parent->generation,
            (const unsigned char *)entry->name, strlen(entry->name),
            1000, 1000, now->tv_sec, now->tv_nsec, node, &result);
    else if (!error)
        error = hash_create_mode(view, parent->object, parent->generation,
            (const unsigned char *)entry->name, strlen(entry->name),
            1000, 1000, now->tv_sec, now->tv_nsec, node, &result, entry->mode & 0777);
    aether_zpl_close(&view);
    dmu_buf_user_evict_wait();
    if (!error)
        error = aether_pool_namespace0_retire(0, result.txg, result.bytes_staged, result.state);
    if (error || S_ISDIR(entry->mode))
        return error;
    size_t offset = 0;
    for (size_t i = 0; i < entry->count; ++i) {
        size_t n = entry->size - offset;
        if (n > DESKTOP_CHUNK)
            n = DESKTOP_CHUNK;
        if (desktop_unpack(&entry->chunks[i], buffer, n))
            return EIO;
        error = aether_zpl_open_write(spa, desktop_dataset, &view);
        if (!error)
            error = aether_zpl_write(view, node->object, node->generation, offset,
                                     buffer, n, now->tv_sec, now->tv_nsec, &result);
        aether_zpl_close(&view);
        dmu_buf_user_evict_wait();
        if (!error)
            error = aether_pool_service_bytes_retire(0, result.txg, result.bytes_staged,
                                                     result.state, n);
        if (error)
            return error;
        arc_flush(spa, B_FALSE);
        offset += n;
    }
    return offset == entry->size ? 0 : EIO;
}
#endif

int aether_seed_desktop(spa_t *);
int aether_seed_desktop(spa_t *spa)
{
    aether_zpl_view *view = NULL;
    admitted = 0;
    int error = aether_zpl_open_write(spa, desktop_dataset, &view);
    if (!error)
        error = aether_zpl_root(view, &nodes[0]);
    for (size_t i = 0; !error && i < sizeof(launch_indices) / sizeof(launch_indices[0]); ++i) {
        const char *name = desktop_tree[launch_indices[i] - 1].name;
        aether_zpl_node shadow;
        if (desktop_lookup(view, nodes[0].object, nodes[0].generation,
                           (const unsigned char *)name, strlen(name), &shadow) != ENOENT)
            error = EEXIST;
    }
#ifndef DESKTOP_COLD
    aether_zpl_close(&view);
    dmu_buf_user_evict_wait();
    struct timespec now;
    if (error || clock_gettime(CLOCK_REALTIME, &now) || now.tv_sec < 0)
        return EIO;
    unsigned char *buffer = kmem_alloc(DESKTOP_BUFFER, KM_SLEEP);
    if (!buffer)
        return ENOMEM;
    for (size_t i = 1; !error && i <= DESKTOP_COUNT; ++i) {
        error = desktop_create(spa, i, buffer, &now);
        /* At most 16 numeric observations for the bounded 512-entry tree.
         * Progress is advisory. Only the verified AF07 handoff admits a seed. */
        if (!error && (i % 32 == 0 || i == DESKTOP_COUNT)) {
            uint64_t progress = i == DESKTOP_COUNT ? 255 : i / 32;
            (void)write(1, &progress, sizeof(progress));
        }
    }
    kmem_free(buffer, DESKTOP_BUFFER);
    if (!error)
        error = aether_zpl_open_write(spa, desktop_dataset, &view);
#endif
    for (size_t i = 1; !error && i <= DESKTOP_COUNT; ++i)
        error = desktop_verify(view, i);
    aether_zpl_close(&view);
    dmu_buf_user_evict_wait();
    if (!error)
        admitted = 1;
    return error;
}
