/* SPDX-License-Identifier: BSD-2-Clause */
/* Included only after the original import and directory primitives. */
#include "zpl-removal.h"
#include <sys/sha2.h>

void aether_zpl_removal_hash(const unsigned char *bytes, size_t length,
                             unsigned char *out)
{
    if (!out)
        return;
    memset(out, 0, 32);
    if (length > 4096 || (!bytes && length))
        return;
    SHA2_CTX state;
    SHA2Init(SHA256, &state);
    if (length)
        SHA2Update(&state, bytes, length);
    SHA2Final(out, &state);
}

int aether_zpl_removal_identity(aether_zpl_view *view, uint64_t *pool,
                                uint64_t *dataset)
{
    if (!pool || !dataset || pool == dataset)
        return EINVAL;
    *pool = *dataset = 0;
    if (!view)
        return EINVAL;
    uint64_t p = spa_guid(dmu_objset_spa(view->os));
    uint64_t d = dmu_objset_fsid_guid(view->os);
    if (!p || !d)
        return EIO;
    *pool = p;
    *dataset = d;
    return 0;
}

int aether_zpl_remove_confirmed(
    aether_zpl_view *view, uint64_t directory, uint64_t directory_generation,
    const unsigned char *name, size_t length, uint64_t object,
    uint64_t generation, uint64_t seconds, uint64_t nanos,
    uint64_t progress_object, uint64_t progress_generation,
    const unsigned char *pin, uint64_t step, aether_zpl_write_result *out)
{
    if (!out)
        return EINVAL;
    memset(out, 0, sizeof(*out));
    static const char *const names[9] = {"bytecount", "LICENSE", "bytecount",
                                         "licenses",  "bin",     "share",
                                         "local",     "usr",     "payload"};
    if (!pin || step >= 9 || !name || length != strlen(names[step]) ||
        memcmp(name, names[step], length))
        return EINVAL;
    unsigned nonzero = 0;
    for (size_t i = 0; i < 32; ++i)
        nonzero |= pin[i];
    if (!nonzero || !object || object == directory ||
        object == progress_object || directory == progress_object)
        return EINVAL;
    char component[256];
    int error = mutation_input(view, seconds, nanos);
    if (!error)
        error = mutation_name(name, length, component);
    if (error)
        return error;
    if (object == view->root.object)
        return EINVAL;
    int is_directory = step >= 2;
    struct mutation_node parent = {0}, child = {0}, progress = {0};
    error = mutation_load(view, directory, directory_generation, 1, &parent);
    if (!error)
        error = import_checked_node(view, &parent);
    uint64_t entry = 0;
    if (!error)
        error = zap_lookup(view->os, directory, component, 8, 1, &entry);
    if (!error &&
        (((entry >> 48) & 0xfff) || ZFS_DIRENT_OBJ(entry) != object ||
         ZFS_DIRENT_TYPE(entry) != IFTODT(is_directory ? S_IFDIR : S_IFREG)))
        error = ESTALE;
    if (!error)
        error = mutation_load(view, object, generation, is_directory, &child);
    if (!error)
        error = import_checked_node(view, &child);
    uint64_t mode =
        is_directory ? S_IFDIR | 0700 : S_IFREG | (step == 0 ? 0755 : 0644);
    if (!error && (child.parent != directory || child.node.mode != mode ||
                   parent.node.size < 3))
        error = ESTALE;
    if (!error && is_directory &&
        (child.node.size != 2 || child.links != 2 || parent.links < 3))
        error = ENOTEMPTY;
    dmu_object_info_t info;
    if (!error)
        error = dmu_object_info(view->os, object, &info);
    if (!error && info.doi_max_offset > UINT64_C(1048576))
        error = EFBIG;
    if (!error)
        error = mutation_load(view, progress_object, progress_generation, 0,
                              &progress);
    if (!error)
        error = import_checked_node(view, &progress);
    if (!error &&
        (progress.node.mode != (S_IFREG | 0600) || progress.node.size != 41))
        error = EINVAL;
    unsigned char bytes[41];
    if (!error)
        error = dmu_read(view->os, progress_object, 0, sizeof(bytes), bytes,
                         DMU_READ_NO_PREFETCH);
    if (!error && memcmp(bytes, pin, 32))
        error = ESTALE;
    for (size_t i = 0; !error && i < 9; ++i)
        if (bytes[32 + i] != (i < step ? 1 : 0))
            error = ESTALE;
    if (error)
        goto done;
    dmu_tx_t *tx = dmu_tx_create(view->os);
    if (!tx) {
        error = ENOMEM;
        goto done;
    }
    dmu_tx_hold_zap(tx, directory, B_FALSE, component);
    dmu_tx_hold_sa(tx, parent.handle, B_FALSE);
    dmu_tx_hold_sa(tx, child.handle, B_FALSE);
    dmu_tx_hold_free(tx, object, 0, DMU_OBJECT_END);
    dmu_tx_hold_write(tx, progress_object, 32 + step, 1);
    dmu_tx_hold_sa(tx, progress.handle, B_FALSE);
    dmu_tx_mark_netfree(tx);
    error = mutation_begin(tx, out);
    if (error)
        goto done;
    error = mutation_bind(tx, out);
    if (!error)
        error = zap_remove(view->os, directory, component, tx);
    if (!error && is_directory) {
        uint64_t links = parent.links - 1;
        error = sa_update(parent.handle, view->attributes[ZPL_LINKS], &links, 8,
                          tx);
    }
    if (!error)
        error = mutation_parent(view, &parent, parent.node.size - 1, seconds,
                                nanos, tx);
    if (!error) {
        uint64_t links = 0;
        error =
            sa_update(child.handle, view->attributes[ZPL_LINKS], &links, 8, tx);
    }
    mutation_release(&child);
    if (!error)
        error = is_directory ? zap_destroy(view->os, object, tx)
                             : dmu_object_free(view->os, object, tx);
    if (!error)
        error = mutation_parent(view, &progress, 41, seconds, nanos, tx);
    if (!error) {
        unsigned char confirmed = 1;
        dmu_write(view->os, progress_object, 32 + step, 1, &confirmed, tx,
                  DMU_READ_NO_PREFETCH);
    }
    error = mutation_finish(view, tx, error, out);
done:
    mutation_release(&progress);
    mutation_release(&child);
    mutation_release(&parent);
    return error;
}
