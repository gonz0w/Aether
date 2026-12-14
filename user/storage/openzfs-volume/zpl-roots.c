/* SPDX-License-Identifier: BSD-2-Clause */
/* Initialize new child filesystems in the userspace OpenZFS engine. The
 * creation sync task owns the transaction, including on callback failure. */
#include <sys/dmu.h>
#include <sys/dmu_objset.h>
#include <sys/sa.h>
#include <sys/spa.h>
#include <sys/stat.h>
#include <sys/zap.h>
#include <sys/zfeature.h>
#include <sys/zfs_acl.h>
#include <sys/zfs_sa.h>
#include <sys/zfs_znode.h>
#include <string.h>
#include "zpl-roots.h"
#include "zpl-write.h"

struct root_creation {
    spa_t *spa;
    uint64_t time[2];
    uint64_t object, generation;
    int error;
};

static int root_directory(objset_t *os, sa_attr_type_t *ids,
                          struct root_creation *root, dmu_tx_t *tx)
{
    root->object = zap_create(os, DMU_OT_DIRECTORY_CONTENTS, DMU_OT_SA,
                              DN_BONUS_SIZE(DNODE_MIN_SIZE), tx);
    if (!root->object || root->object >= (UINT64_C(1) << 48))
        return EIO;
    sa_handle_t *handle = NULL;
    int error = sa_handle_get(os, root->object, NULL, SA_HDL_PRIVATE, &handle);
    if (error)
        return error;

    uint64_t mode = S_IFDIR | 0755, size = 2, links = 2, owner = 0, count = 3;
    uint64_t flags =
        ZFS_ARCHIVE | ZFS_AV_MODIFIED | ZFS_ACL_TRIVIAL | ZFS_ACL_PROTECTED;
    uint32_t read = ACE_READ_ATTRIBUTES | ACE_READ_NAMED_ATTRS | ACE_READ_ACL |
                    ACE_SYNCHRONIZE | ACE_READ_DATA | ACE_EXECUTE;
    zfs_ace_hdr_t acl[3] = {
        {ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_OWNER,
         read | ACE_WRITE_DATA | ACE_APPEND_DATA | ACE_DELETE_CHILD |
             ACE_WRITE_ATTRIBUTES | ACE_WRITE_NAMED_ATTRS | ACE_WRITE_ACL |
             ACE_WRITE_OWNER},
        {ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_GROUP | ACE_IDENTIFIER_GROUP, read},
        {ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_EVERYONE, read}};

    /* zpl_get_file_info consumes the fixed leading SA offsets. */
    sa_bulk_attr_t attrs[14];
    int n = 0;
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_MODE], NULL, &mode, 8);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_SIZE], NULL, &size, 8);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_GEN], NULL, &root->generation, 8);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_UID], NULL, &owner, 8);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_GID], NULL, &owner, 8);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_PARENT], NULL, &root->object, 8);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_FLAGS], NULL, &flags, 8);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_ATIME], NULL, root->time, 16);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_MTIME], NULL, root->time, 16);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_CTIME], NULL, root->time, 16);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_CRTIME], NULL, root->time, 16);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_LINKS], NULL, &links, 8);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_DACL_COUNT], NULL, &count, 8);
    SA_ADD_BULK_ATTR(attrs, n, ids[ZPL_DACL_ACES], NULL, acl, sizeof(acl));
    error = sa_replace_all_by_template(handle, attrs, n, tx);
    sa_handle_destroy(handle);
    return error;
}

static int populate(objset_t *os, struct root_creation *root, dmu_tx_t *tx)
{
    if (dmu_objset_spa(os) != root->spa)
        return EXDEV;
    if (os->os_encrypted || !dmu_objset_userused_enabled(os) ||
        !dmu_objset_userspace_present(os))
        return ENOTSUP;
    root->generation = dmu_tx_get_txg(tx);
    if (!root->generation)
        return EIO;
    int error = zap_create_claim(os, MASTER_NODE_OBJ, DMU_OT_MASTER_NODE,
                                 DMU_OT_NONE, 0, tx);
    if (error)
        return error;
    uint64_t version = ZPL_VERSION_SA;
    error = zap_add(os, MASTER_NODE_OBJ, ZPL_VERSION_STR, 8, 1, &version, tx);
    if (error)
        return error;
    uint64_t sa = zap_create(os, DMU_OT_SA_MASTER_NODE, DMU_OT_NONE, 0, tx);
    if (!sa)
        return EIO;
    error = zap_add(os, MASTER_NODE_OBJ, ZFS_SA_ATTRS, 8, 1, &sa, tx);
    if (error)
        return error;
    uint64_t queue = zap_create(os, DMU_OT_UNLINKED_SET, DMU_OT_NONE, 0, tx);
    if (!queue)
        return EIO;
    error = zap_add(os, MASTER_NODE_OBJ, ZFS_UNLINKED_SET, 8, 1, &queue, tx);
    if (error)
        return error;
    sa_attr_type_t *ids = NULL;
    error = sa_setup(os, sa, zfs_attr_table, ZPL_END, &ids);
    if (!error)
        error = root_directory(os, ids, root, tx);
    if (error)
        return error;
    return zap_add(os, MASTER_NODE_OBJ, ZFS_ROOT_OBJ, 8, 1, &root->object, tx);
}

static void create_root(objset_t *os, void *arg, cred_t *cred, dmu_tx_t *tx)
{
    (void)cred;
    struct root_creation *root = arg;
    root->error = populate(os, root, tx);
}

int aether_zpl_initialize_roots(spa_t *spa, uint64_t guid, uint64_t seconds,
                                uint64_t nanos, aether_zpl_roots *out)
{
    if (!out)
        return EINVAL;
    *out = (aether_zpl_roots){0};
    if (!spa || !guid || seconds > INT64_MAX || nanos >= 1000000000)
        return EINVAL;
    if (!spa_writeable(spa))
        return EROFS;
    if (strcmp(spa_name(spa), "rpool") || spa_guid(spa) != guid)
        return EXDEV;
    if (spa_version(spa) != SPA_VERSION_FEATURES)
        return ENOTSUP;
    for (spa_feature_t f = 0; f < SPA_FEATURES; ++f)
        if (spa_feature_is_enabled(spa, f))
            return ENOTSUP;

    static const char *const names[] = {"rpool/ROOT", "rpool/ROOT/default",
                                        "rpool/ROOT/home"};
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); ++i) {
        /* The sync callback has no return value. A missing callback or one
         * that failed after assignment must never appear successful. */
        struct root_creation root = {
            .spa = spa, .time = {seconds, nanos}, .error = EIO};
        ++out->attempted;
        int error = dmu_objset_create(names[i], DMU_OST_ZFS, 0, NULL,
                                      create_root, &root);
        if (error || root.error)
            return error ? error : root.error;
        aether_zpl_view *view = NULL;
        error = aether_zpl_open_write(spa, names[i], &view);
        if (error)
            return error;
        aether_zpl_node node;
        error = aether_zpl_root(view, &node);
        aether_zpl_close(&view);
        if (error)
            return error;
        if (node.object != root.object || node.generation != root.generation ||
            node.mode != (S_IFDIR | 0755) || node.size != 2)
            return EIO;
        ++out->verified;
    }
    return 0;
}
