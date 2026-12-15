/* SPDX-License-Identifier: BSD-2-Clause */
/* Closed installer operation. Every name and byte comes from the sealed build.
 * No call accepts a client path. Once a mutation is assigned, any error retires
 * the entire engine. The receipt is written only after all preceding payloads match.
 */
#include <sys/arc.h>
#include "base-payload.h"
#include "root-provider.h"

#define ROOT_INSTALL_CHUNK (128U * 1024U)
#define ROOT_INSTALL_MAX (8U * 1024U * 1024U)
static const unsigned char install_directory[] = "aether-base";
static const char *const install_files[] = {
    "filesystem.elf", "owner.bin", "zsh.elf", "boot-data.bin",
#ifdef AETHER_ROOT_SETTINGS
    "first-boot.bin",
#endif
    "installed.json"};
static unsigned char install_readback[4096];
#ifdef AETHER_ROOT_SETTINGS
static unsigned char install_settings[AETHER_INSTALL_SETTINGS_BYTES];
static int install_settings_ready;
#ifdef AETHER_SETTINGS_FIXTURE
static int settings_fixture_refusal;
#endif

static int settings_consumer(spa_t *spa)
{
#ifdef AETHER_INSTALLED_SERVICE
    return spa_writeable(spa);
#else
    return !spa_writeable(spa); /* Cold verification only, never creation. */
#endif
}

/* Publish disk bytes only after the full selected root passes verification. */
int aether_install_settings_read(unsigned char *out, size_t length)
{
    if (!out || length != sizeof(install_settings))
        return EINVAL;
    if (!install_settings_ready)
        return EIO;
    memcpy(out, install_settings, sizeof(install_settings));
    return 0;
}
#endif

static int install_metadata(aether_zpl_view *view, const aether_zpl_node *node,
                              uint64_t parent, uint64_t mode, uint64_t size,
                              uint64_t links)
{
    aether_zpl_metadata actual = {0};
    int error = aether_zpl_install_getattr(view, node->object, node->generation, &actual);
    if (!error && (actual.node.object != node->object ||
        actual.node.generation != node->generation || actual.node.mode != mode ||
        actual.node.size != size || actual.uid || actual.gid ||
        actual.parent != parent || actual.links != links))
        error = EIO;
    return error;
}

static int install_child(aether_zpl_view *view, const aether_zpl_node *root,
                           unsigned count, aether_zpl_node *directory)
{
    int error = install_metadata(view, root, root->object, S_IFDIR | 0755, 3, 3);
    if (!error)
        error = aether_zpl_lookup(view, root->object, root->generation,
            install_directory, sizeof(install_directory) - 1, directory);
    if (!error && directory->object == root->object)
        error = EIO;
    if (!error)
        error = install_metadata(view, directory, root->object, S_IFDIR | 0700,
                                  2 + count, 2);
    return error;
}

/* The upstream ARC minimum alone is the size of our entire domain.
 * After each full comparison or confirmed write retirement, make one
 * best-effort pass over evictable buffers in this pool. Never wait for
 * pinned buffers, retry an operation or treat eviction as a sync. */
static int install_contents(spa_t *spa, aether_zpl_view *view,
                            const aether_zpl_node *file, unsigned index)
{
    size_t size = base_size(index);
#ifdef AETHER_INSTALLED_SERVICE
    SHA2_CTX ctx;
    SHA2Init(SHA256, &ctx);
#endif
    for (size_t offset = 0; offset < size;) {
        size_t count = size - offset;
        if (count > ROOT_INSTALL_CHUNK)
            count = ROOT_INSTALL_CHUNK;
#ifndef AETHER_INSTALLED_SERVICE
        const unsigned char *bytes = NULL;
        size_t decoded = 0;
        int error = base_chunk(index, offset, &bytes, &decoded);
        if (error)
            return error;
        if (!bytes || decoded != count)
            return EIO;
#endif
        for (size_t copied = 0; copied < count;) {
            size_t wanted = count - copied, got = 0;
            if (wanted > sizeof(install_readback))
                wanted = sizeof(install_readback);
            int error = aether_zpl_read(view, file->object, file->generation,
                offset + copied, install_readback, wanted, &got);
            if (error)
                return error;
            if (got != wanted)
                return EIO;
#ifdef AETHER_INSTALLED_SERVICE
            SHA2Update(&ctx, install_readback, wanted);
#else
            if (memcmp(install_readback, bytes + copied, wanted))
                return EIO;
#endif
#ifdef AETHER_ROOT_SETTINGS
            if (index == 4 && settings_consumer(spa)) {
                if (size != sizeof(install_settings) || offset + copied + wanted > size)
                    return EIO;
                memcpy(install_settings + offset + copied, install_readback, wanted);
            }
#endif
            copied += wanted;
        }
        arc_flush(spa, B_FALSE);
        offset += count;
    }
#ifdef AETHER_INSTALLED_SERVICE
    unsigned char digest[32];
    SHA2Final(digest, &ctx);
#ifdef AETHER_SETTINGS_FIXTURE
    if (index == 4 && memcmp(digest, base_files[index].digest, sizeof(digest)))
        settings_fixture_refusal = 2;
#endif
    return memcmp(digest, base_files[index].digest, sizeof(digest)) ? EIO : 0;
#else
    return 0;
#endif
}

static int install_verify_payload(spa_t *spa, aether_zpl_view *view,
                                    const aether_zpl_node *directory,
                                    unsigned files)
{
    uint64_t objects[AETHER_INSTALL_FILES] = {0};
    for (unsigned i = 0; i < files; ++i) {
        aether_zpl_node file = {0};
        int error = aether_zpl_lookup(view, directory->object,
            directory->generation, (const unsigned char *)install_files[i],
            strlen(install_files[i]), &file);
#ifdef AETHER_SETTINGS_FIXTURE
        if (i == 4 && error == ENOENT)
            settings_fixture_refusal = 1;
#endif
        if (!error && file.object == directory->object)
            error = EIO;
        for (unsigned j = 0; !error && j < i; ++j)
            if (file.object == objects[j])
                error = EIO;
        if (!error)
            error = install_metadata(view, &file, directory->object,
                S_IFREG | (i < 3 ? 0700 : 0600), base_size(i), 1);
        if (!error)
            error = install_contents(spa, view, &file, i);
        if (error)
            return error;
        objects[i] = file.object;
    }
    return 0;
}

#ifdef AETHER_INSTALLED_SERVICE
/* The dataset is private to the service. Accept pristine storage or both
 * existing roots, and reject an interrupted or unrelated top-level layout. */
static int install_home(aether_zpl_view *view, const aether_zpl_node *root)
{
    aether_zpl_node children[2] = {0};
    const char *const names[] = {"pkg", "home"};
    unsigned found = 0;
    for (unsigned i = 0; i < 2; ++i) {
        int error = aether_zpl_lookup(view, root->object, root->generation,
            (const unsigned char *)names[i], strlen(names[i]), &children[i]);
        if (error == ENOENT)
            continue;
        if (error)
            return error;
        aether_zpl_metadata actual = {0};
        const aether_zpl_node *node = &children[i];
        error = aether_zpl_getattr(view, node->object, node->generation, &actual);
        if (error)
            return error;
        if (!node->object || !node->generation || node->object == root->object ||
            (i && node->object == children[0].object) ||
            actual.node.object != node->object || actual.node.generation != node->generation ||
            actual.node.mode != (S_IFDIR | 0700) || actual.node.size != node->size ||
            actual.node.size < 2 || actual.node.size > 4098 || actual.uid != 1000 ||
            actual.gid != 1000 || actual.parent != root->object || actual.links != 2)
            return EIO;
        ++found;
    }
    if (found != 0 && found != 2)
        return EIO;
    return install_metadata(view, root, root->object, S_IFDIR | 0755,
                             2 + found, 2 + found);
}
#endif

static int verify_install(spa_t *spa)
{
    int error = 0;
#ifdef AETHER_SETTINGS_FIXTURE
    settings_fixture_refusal = 0;
#endif
#ifdef AETHER_ROOT_SETTINGS
    install_settings_ready = 0;
    memset(install_settings, 0, sizeof(install_settings));
#endif
#ifdef AETHER_INSTALLED_SERVICE
    if (!spa_writeable(spa))
        return EROFS;
    error = aether_install_validate();
#endif
    for (unsigned i = 0; !error && i < 3; ++i) {
        aether_zpl_view *view = NULL;
        aether_zpl_node root = {0}, directory = {0};
        error = spa_writeable(spa)
            ? aether_zpl_open_write(spa, root_names[i], &view)
            : aether_zpl_open(spa, root_names[i], &view);
        if (!error)
            error = aether_zpl_root(view, &root);
        if (!error && i != 1)
#ifdef AETHER_INSTALLED_SERVICE
            error = i == 2 ? install_home(view, &root)
                : install_metadata(view, &root, root.object, S_IFDIR | 0755, 2, 2);
#else
            error = install_metadata(view, &root, root.object, S_IFDIR | 0755, 2, 2);
#endif
        if (!error && i == 1)
            error = install_child(view, &root, AETHER_INSTALL_FILES, &directory);
        if (!error && i == 1)
            error = install_verify_payload(spa, view, &directory, AETHER_INSTALL_FILES);
        aether_zpl_close(&view);
    }
#ifdef AETHER_ROOT_SETTINGS
    install_settings_ready = !error && settings_consumer(spa);
#endif
    return error;
}

#ifdef AETHER_SETTINGS_FIXTURE
#if !defined(AETHER_INSTALLED_SERVICE) || !defined(AETHER_ROOT_SETTINGS) || \
    (AETHER_SETTINGS_FIXTURE != 1 && AETHER_SETTINGS_FIXTURE != 2)
#error "Settings fixture requires a sealed installed missing or corrupt profile"
#endif
static int settings_fixture_consumed;

/* Only the sealed test engine calls this after complete root verification.
 * It consumes one mutation and always refuses service startup. */
static int settings_fixture(spa_t *spa)
{
    if (settings_fixture_consumed)
        return 203;
    settings_fixture_consumed = 1;
    if (!install_settings_ready || !spa_writeable(spa))
        return 203;
    unsigned char wanted[AETHER_INSTALL_SETTINGS_BYTES];
    memcpy(wanted, install_settings, sizeof(wanted));
    install_settings_ready = 0;
    aether_zpl_view *view = NULL;
    aether_zpl_node root = {0}, directory = {0}, file = {0};
    aether_zpl_write_result result = {0};
    struct timespec now;
    if (clock_gettime(CLOCK_REALTIME, &now) || now.tv_sec < 0 ||
        now.tv_nsec < 0 || now.tv_nsec >= 1000000000)
        return 203;
    int error = aether_zpl_open_write(spa, root_names[1], &view);
    if (!error)
        error = aether_zpl_root(view, &root);
    if (!error)
        error = install_child(view, &root, AETHER_INSTALL_FILES, &directory);
    if (!error)
        error = aether_zpl_lookup(view, directory.object, directory.generation,
            (const unsigned char *)"first-boot.bin", 14, &file);
    if (!error)
        error = install_metadata(view, &file, directory.object, S_IFREG | 0600,
                                  sizeof(wanted), 1);
#if AETHER_SETTINGS_FIXTURE == 1
    if (!error)
        error = aether_zpl_rename(view, directory.object, directory.generation,
            (const unsigned char *)"first-boot.bin", 14,
            (const unsigned char *)"first-boot.hidden", 17,
            file.object, file.generation, now.tv_sec, now.tv_nsec, &result);
#else
    wanted[16] ^= 1;
    if (!error)
        error = aether_zpl_write(view, file.object, file.generation, 16,
            wanted + 16, 1, now.tv_sec, now.tv_nsec, &result);
#endif
    aether_zpl_close(&view);
    dmu_buf_user_evict_wait();
    if (error)
        return 203;
#if AETHER_SETTINGS_FIXTURE == 1
    error = aether_pool_namespace0_retire(0, result.txg, result.bytes_staged, result.state);
#else
    error = aether_pool_service_bytes_retire(0, result.txg, result.bytes_staged, result.state, 1);
#endif
    if (!error)
        error = aether_zpl_open_write(spa, root_names[1], &view);
    aether_zpl_node observed = {0};
#if AETHER_SETTINGS_FIXTURE == 1
    if (!error) {
        int missing = aether_zpl_lookup(view, directory.object, directory.generation,
            (const unsigned char *)"first-boot.bin", 14, &observed);
        error = missing == ENOENT ? 0 : EIO;
    }
    const unsigned char *name = (const unsigned char *)"first-boot.hidden";
    size_t length = 17;
#else
    const unsigned char *name = (const unsigned char *)"first-boot.bin";
    size_t length = 14;
#endif
    if (!error)
        error = aether_zpl_lookup(view, directory.object, directory.generation, name, length, &observed);
    if (!error && (observed.object != file.object || observed.generation != file.generation))
        error = EIO;
    if (!error)
        error = install_metadata(view, &observed, directory.object, S_IFREG | 0600, sizeof(wanted), 1);
    unsigned char actual[AETHER_INSTALL_SETTINGS_BYTES];
    size_t got = 0;
    if (!error)
        error = aether_zpl_read(view, observed.object, observed.generation, 0, actual, sizeof(actual), &got);
    if (!error && (got != sizeof(actual) || memcmp(actual, wanted, sizeof(actual))))
        error = EIO;
    aether_zpl_close(&view);
    if (error)
        return 203;
    error = verify_install(spa);
    int refused = error == (AETHER_SETTINGS_FIXTURE == 1 ? ENOENT : EIO) &&
        !install_settings_ready && settings_fixture_refusal == AETHER_SETTINGS_FIXTURE;
    install_settings_ready = 0;
    if (!refused)
        return 203;
    return 200 + AETHER_SETTINGS_FIXTURE;
}
#endif

#ifndef AETHER_ROOT_GUID
static int install_retire(aether_zpl_view **view, int error,
                            const aether_zpl_write_result *result, size_t bytes)
{
    aether_zpl_close(view);
    dmu_buf_user_evict_wait();
    if (error)
        return error;
    return bytes ? aether_pool_service_bytes_retire(0, result->txg,
        result->bytes_staged, result->state, bytes)
        : aether_pool_namespace0_retire(0, result->txg, result->bytes_staged,
                                         result->state);
}

static int install_file(spa_t *spa, const struct timespec *now, unsigned index)
{
    aether_zpl_view *view = NULL;
    aether_zpl_node root = {0}, directory = {0}, file = {0};
    aether_zpl_write_result result = {0};
    int error = aether_zpl_open_write(spa, root_names[1], &view);
    if (!error)
        error = aether_zpl_root(view, &root);
    if (!error)
        error = install_child(view, &root, index, &directory);
    /* Receipt creation is allowed only after every earlier payload matches. */
    if (!error && index == AETHER_INSTALL_RECORD)
        error = install_verify_payload(spa, view, &directory, AETHER_INSTALL_RECORD);
    if (!error)
        error = aether_zpl_install_create(view, directory.object,
            directory.generation, index, now->tv_sec, now->tv_nsec, &file, &result);
    if (!error)
        error = install_metadata(view, &file, directory.object,
            S_IFREG | (index < 3 ? 0700 : 0600), 0, 1);
    error = install_retire(&view, error, &result, 0);
    if (error)
        return error;
    for (size_t offset = 0; offset < base_size(index);) {
        const unsigned char *bytes = NULL;
        size_t count = 0, expected = base_size(index) - offset;
        if (expected > ROOT_INSTALL_CHUNK)
            expected = ROOT_INSTALL_CHUNK;
        error = base_chunk(index, offset, &bytes, &count);
        if (!error && (!bytes || count != expected))
            error = EIO;
        if (!error)
            error = aether_zpl_open_write(spa, root_names[1], &view);
        if (!error)
            error = install_metadata(view, &file, directory.object,
                S_IFREG | (index < 3 ? 0700 : 0600), offset, 1);
        if (!error)
            error = aether_zpl_write(view, file.object, file.generation,
                offset, bytes, count, now->tv_sec, now->tv_nsec, &result);
        error = install_retire(&view, error, &result, count);
        if (error)
            return error;
        arc_flush(spa, B_FALSE);
        offset += count;
    }
    return 0;
}

static int create_install(spa_t *spa, const struct timespec *now)
{
    int error;
    aether_zpl_view *view = NULL;
    aether_zpl_node root = {0}, directory = {0};
    aether_zpl_write_result result = {0};
    uint64_t available = 0;
    error = aether_zpl_open_write(spa, root_names[1], &view);
    if (!error)
        error = aether_zpl_root(view, &root);
    if (!error)
        error = install_metadata(view, &root, root.object, S_IFDIR | 0755, 2, 2);
    if (!error)
        error = aether_zpl_install_available(view, &available);
    if (!error && available < 16U * 1024U * 1024U)
        error = ENOSPC;
    if (!error)
        error = aether_zpl_mkdir(view, root.object, root.generation,
            install_directory, sizeof(install_directory) - 1, 0, 0,
            now->tv_sec, now->tv_nsec, &directory, &result);
    if (!error)
        error = install_metadata(view, &directory, root.object, S_IFDIR | 0700, 2, 2);
    error = install_retire(&view, error, &result, 0);
    for (unsigned i = 0; !error && i < AETHER_INSTALL_FILES; ++i)
        error = install_file(spa, now, i);
    return error;
}
#endif
