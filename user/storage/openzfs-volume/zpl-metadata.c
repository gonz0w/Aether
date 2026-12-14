/* SPDX-License-Identifier: BSD-2-Clause */
/* Additive unselected provider; original DMU/SA owns on-disk decoding. */
#include "zpl-directories.c"
#include "zpl-metadata.h"

#ifdef AETHER_FS_PACKAGE_HASH
#include <sys/zfs_acl.h>
/* Pure comparison of actual original SA observations; no permission is minted. */
static int hash_private_acl(uint64_t mode, uint64_t flags, uint64_t uid,
                            uint64_t gid, uint64_t count, int bytes,
                            const zfs_ace_hdr_t acl[3])
{
#ifdef AETHER_FS_PACKAGE_IMPORT
    return import_acl_matches(mode, flags, uid, gid, count, bytes, acl);
#else
    int directory = mode == (S_IFDIR | 0700);
    int executable = mode == (S_IFREG | 0700);
    if ((!directory && !executable && mode != (S_IFREG | 0600)) ||
        uid != 1000 || gid != 1000 || count != 3 || bytes != 3 * (int)sizeof(*acl) ||
        (flags & (ZFS_ACL_TRIVIAL | ZFS_ACL_PROTECTED)) != (ZFS_ACL_TRIVIAL | ZFS_ACL_PROTECTED) ||
        (flags & (ZFS_INHERIT_ACE | ZFS_PROJINHERIT | ZFS_IMMUTABLE | ZFS_APPENDONLY | ZFS_READONLY | ZFS_XATTR)))
        return EACCES;
    uint32_t common = ACE_READ_ATTRIBUTES | ACE_READ_NAMED_ATTRS | ACE_READ_ACL | ACE_SYNCHRONIZE;
    zfs_ace_hdr_t expected[3] = {
        {ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_OWNER,
         common | ACE_READ_DATA | ACE_WRITE_DATA | ACE_APPEND_DATA | ACE_WRITE_ATTRIBUTES |
         ACE_WRITE_NAMED_ATTRS | ACE_WRITE_ACL | ACE_WRITE_OWNER |
         (directory || executable ? ACE_EXECUTE : 0) | (directory ? ACE_DELETE_CHILD : 0)},
        {ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_GROUP | ACE_IDENTIFIER_GROUP, common},
        {ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_EVERYONE, common}};
    return memcmp(acl, expected, sizeof(expected)) ? EACCES : 0;
#endif
}
static int hash_checked_acl(aether_zpl_view *view, sa_handle_t *handle,
                            const aether_zpl_metadata *metadata)
{
    aether_zpl_node root = {0};
    int error = aether_zpl_root(view, &root);
    if (error) return error;
    /* The pre-existing dataset root is observed, not provisioned as a package
     * object. Its actual metadata remains unchanged and grants only explicit
     * root lookup/read scope. Every package descendant must match the ACL. */
    if (metadata->node.object == root.object && metadata->node.generation == root.generation)
        return 0;
    uint64_t count = 0; int bytes = 0; zfs_ace_hdr_t acl[3] = {0};
    error = sa_lookup(handle, view->attributes[ZPL_DACL_COUNT], &count, sizeof(count));
    if (!error) error = sa_size(handle, view->attributes[ZPL_DACL_ACES], &bytes);
    if (!error && (count != 3 || bytes != (int)sizeof(acl))) return EACCES;
    if (!error) error = sa_lookup(handle, view->attributes[ZPL_DACL_ACES], acl, sizeof(acl));
    if (!error) error = hash_private_acl(metadata->node.mode, metadata->flags,
        metadata->uid, metadata->gid, count, bytes, acl);
    return error;
}
#endif
static int metadata_getattr(aether_zpl_view *view, uint64_t object,
                             uint64_t generation, aether_zpl_metadata *out,
                             int check_acl)
{
    if (!out)
        return EINVAL;
    memset(out, 0, sizeof(*out));
    if (!view || !object || !generation)
        return EINVAL;
    aether_zpl_metadata metadata = {0};
    int error = aether_zpl_load(view, object, &metadata.node, &metadata.parent);
    if (error)
        return error;
    if (metadata.node.generation != generation)
        return ESTALE;
    sa_handle_t *handle = NULL;
    error = sa_handle_get(view->os, object, NULL, SA_HDL_PRIVATE, &handle);
    if (error)
        return error;
    sa_bulk_attr_t attrs[8];
    int n = 0;
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_LINKS], NULL,
                     &metadata.links, 8);
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_UID], NULL, &metadata.uid,
                     8);
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_GID], NULL, &metadata.gid,
                     8);
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_FLAGS], NULL,
                     &metadata.flags, 8);
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_ATIME], NULL,
                     &metadata.atime, 16);
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_MTIME], NULL,
                     &metadata.mtime, 16);
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_CTIME], NULL,
                     &metadata.ctime, 16);
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_CRTIME], NULL,
                     &metadata.birthtime, 16);
    error = sa_bulk_lookup(handle, attrs, n);
#ifdef AETHER_FS_PACKAGE_HASH
    if (!error && check_acl) error = hash_checked_acl(view, handle, &metadata);
#else
    (void)check_acl;
#endif
    sa_handle_destroy(handle);
    if (error)
        return error;
    if (!metadata.links)
        return ENOENT;
    if (metadata.flags & ZFS_XATTR)
        return ENOTSUP;
    const aether_zpl_time *times[] = {&metadata.atime, &metadata.mtime,
                                      &metadata.ctime, &metadata.birthtime};
    for (size_t i = 0; i < sizeof(times) / sizeof(times[0]); ++i)
        if (times[i]->nanoseconds >= UINT64_C(1000000000))
            return EIO;
    *out = metadata;
    return 0;
}

int aether_zpl_getattr(aether_zpl_view *view, uint64_t object,
                       uint64_t generation, aether_zpl_metadata *out)
{
    return metadata_getattr(view, object, generation, out, 1);
}

#ifdef AETHER_FS_PACKAGE_QUERY
#include "zpl-query.inc"
#endif
