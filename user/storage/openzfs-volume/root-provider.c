/* SPDX-License-Identifier: BSD-2-Clause */
/* Compiled only in the sealed installer build, beside its bounded generated
 * write provider. Ordinary providers and their pins retain their source bytes. */
#ifndef AETHER_ROOT_INSTALL
#error "Installer provider requires its selected profile"
#endif
#include "zpl-metadata.c"
#include "root-provider.h"
#ifdef AETHER_INSTALLED_SERVICE
#include "zpl-context.h"
#include "zpl-context.inc"
#endif

#ifndef AETHER_INSTALLED_SERVICE
int aether_zpl_install_create(aether_zpl_view *view, uint64_t directory,
    uint64_t generation, unsigned index, uint64_t seconds, uint64_t nanos,
    aether_zpl_node *created, aether_zpl_write_result *result)
{
    static const char *const names[] = {
        "filesystem.elf", "owner.bin", "zsh.elf", "boot-data.bin",
#ifdef AETHER_ROOT_SETTINGS
        "first-boot.bin",
#endif
        "installed.json"};
    if (created)
        memset(created, 0, sizeof(*created));
    if (result)
        memset(result, 0, sizeof(*result));
    if (index >= sizeof(names) / sizeof(*names))
        return EINVAL;
    return hash_create_mode(view, directory, generation,
        (const unsigned char *)names[index], strlen(names[index]), 0, 0,
        seconds, nanos, created, result, index < 3 ? 0700 : 0600);
}

int aether_zpl_install_available(aether_zpl_view *view, uint64_t *available)
{
    if (!available)
        return EINVAL;
    *available = 0;
    if (!view || !spa_writeable(dmu_objset_spa(view->os)))
        return EROFS;
    uint64_t referenced = 0, used_objects = 0, free_objects = 0;
    dmu_objset_space(view->os, &referenced, available, &used_objects, &free_objects);
    return free_objects >= AETHER_INSTALL_FILES + 1 ? 0 : ENOSPC;
}
#endif

int aether_zpl_install_getattr(aether_zpl_view *view, uint64_t object,
    uint64_t generation, aether_zpl_metadata *out)
{
    if (!out)
        return EINVAL;
    memset(out, 0, sizeof(*out));
    aether_zpl_metadata actual = {0};
#ifdef AETHER_INSTALLED_SERVICE
    /* System-file inspection bypasses only the package ACL policy. The
     * exact root-owned ACL below remains mandatory before publishing data. */
    int error = metadata_getattr(view, object, generation, &actual, 0);
#else
    int error = aether_zpl_getattr(view, object, generation, &actual);
#endif
    if (error)
        return error;
    if (actual.uid || actual.gid ||
        (actual.flags & (ZFS_INHERIT_ACE | ZFS_PROJINHERIT | ZFS_IMMUTABLE |
            ZFS_APPENDONLY | ZFS_READONLY | ZFS_XATTR)) ||
        (actual.flags & (ZFS_ACL_TRIVIAL | ZFS_ACL_PROTECTED)) !=
            (ZFS_ACL_TRIVIAL | ZFS_ACL_PROTECTED))
        return EACCES;
    aether_zpl_node root = {0};
    error = aether_zpl_root(view, &root);
    if (error)
        return error;
    if (object == root.object && generation == root.generation) {
        *out = actual;
        return 0;
    }
    int directory = actual.node.mode == (S_IFDIR | 0700);
    int executable = actual.node.mode == (S_IFREG | 0700);
    if (!directory && !executable && actual.node.mode != (S_IFREG | 0600))
        return EACCES;
    sa_handle_t *handle = NULL;
    error = sa_handle_get(view->os, object, NULL, SA_HDL_PRIVATE, &handle);
    if (error)
        return error;
    uint64_t count = 0;
    int bytes = 0;
    zfs_ace_hdr_t acl[3] = {0};
    error = sa_lookup(handle, view->attributes[ZPL_DACL_COUNT], &count, sizeof(count));
    if (!error)
        error = sa_size(handle, view->attributes[ZPL_DACL_ACES], &bytes);
    if (!error && (count != 3 || bytes != (int)sizeof(acl)))
        error = EACCES;
    if (!error)
        error = sa_lookup(handle, view->attributes[ZPL_DACL_ACES], acl, sizeof(acl));
    sa_handle_destroy(handle);
    if (error)
        return error;
    uint32_t common = ACE_READ_ATTRIBUTES | ACE_READ_NAMED_ATTRS |
        ACE_READ_ACL | ACE_SYNCHRONIZE;
    const zfs_ace_hdr_t wanted[3] = {
        {ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_OWNER,
            common | ACE_READ_DATA | ACE_WRITE_DATA | ACE_APPEND_DATA |
            ACE_WRITE_ATTRIBUTES | ACE_WRITE_NAMED_ATTRS | ACE_WRITE_ACL |
            ACE_WRITE_OWNER | (directory || executable ? ACE_EXECUTE : 0) |
            (directory ? ACE_DELETE_CHILD : 0)},
        {ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_GROUP | ACE_IDENTIFIER_GROUP, common},
        {ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_EVERYONE, common}};
    if (memcmp(acl, wanted, sizeof(wanted)))
        return EACCES;
    *out = actual;
    return 0;
}
