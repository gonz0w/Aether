/* SPDX-License-Identifier: BSD-2-Clause */
/* The harness includes actual selected C functions and upstream ACL constants.
 * Storage allocation/transactions are not simulated by these host controls. */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include "zpl-mutate.h"
#include "hash-acl-constants.h"
static unsigned effects;
int hash_create_mode(aether_zpl_view *view, uint64_t directory,
                     uint64_t generation, const unsigned char *name,
                     size_t length, uint64_t uid, uint64_t gid,
                     uint64_t seconds, uint64_t nanos, aether_zpl_node *created,
                     aether_zpl_write_result *out, uint64_t permissions)
{
    (void)view;
    (void)directory;
    (void)generation;
    (void)name;
    (void)length;
    (void)uid;
    (void)gid;
    (void)seconds;
    (void)nanos;
    ++effects;
    created->mode = S_IFREG | permissions;
    out->txg = 1;
    out->state = 2;
    return 0;
}
#include "hash-private-functions.inc"
static void acl_for(unsigned mode, zfs_ace_hdr_t acl[3])
{
    uint32_t common = ACE_READ_ATTRIBUTES | ACE_READ_NAMED_ATTRS |
                      ACE_READ_ACL | ACE_SYNCHRONIZE;
    uint32_t owner = common | ACE_READ_DATA | ACE_WRITE_DATA | ACE_APPEND_DATA |
                     ACE_WRITE_ATTRIBUTES | ACE_WRITE_NAMED_ATTRS |
                     ACE_WRITE_ACL | ACE_WRITE_OWNER;
    if (mode & 0100)
        owner |= ACE_EXECUTE;
    if ((mode & S_IFMT) == S_IFDIR)
        owner |= ACE_DELETE_CHILD;
    acl[0] = (zfs_ace_hdr_t){ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_OWNER, owner};
    acl[1] = (zfs_ace_hdr_t){ACE_ACCESS_ALLOWED_ACE_TYPE,
                             ACE_GROUP | ACE_IDENTIFIER_GROUP, common};
    acl[2] = (zfs_ace_hdr_t){ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_EVERYONE, common};
}
int main(void)
{
    uint64_t flags = ZFS_ACL_TRIVIAL | ZFS_ACL_PROTECTED;
    for (unsigned i = 0; i < 3; ++i) {
        unsigned mode = i == 0   ? S_IFDIR | 0700
                        : i == 1 ? S_IFREG | 0700
                                 : S_IFREG | 0600;
        zfs_ace_hdr_t acl[3];
        acl_for(mode, acl);
        assert(!hash_private_acl(mode, flags, 1000, 1000, 3, sizeof(acl), acl));
        assert(hash_private_acl(mode, flags, 0, 1000, 3, sizeof(acl), acl));
        assert(hash_private_acl(mode, flags, 1000, 0, 3, sizeof(acl), acl));
        assert(hash_private_acl(mode, flags, 1000, 1000, 4, sizeof(acl), acl));
        assert(
            hash_private_acl(mode, flags, 1000, 1000, 3, sizeof(acl) - 1, acl));
        assert(hash_private_acl(mode, flags & ~ZFS_ACL_PROTECTED, 1000, 1000, 3,
                                sizeof(acl), acl));
        assert(hash_private_acl(mode, flags | ZFS_INHERIT_ACE, 1000, 1000, 3,
                                sizeof(acl), acl));
        assert(hash_private_acl(mode | 0001, flags, 1000, 1000, 3, sizeof(acl),
                                acl));
        acl[0].z_type = ACE_ACCESS_DENIED_ACE_TYPE;
        assert(hash_private_acl(mode, flags, 1000, 1000, 3, sizeof(acl), acl));
        acl_for(mode, acl);
        acl[2].z_access_mask |= ACE_EXECUTE;
        assert(hash_private_acl(mode, flags, 1000, 1000, 3, sizeof(acl), acl));
        acl_for(mode, acl);
        acl[0].z_access_mask ^= ACE_EXECUTE;
        assert(hash_private_acl(mode, flags, 1000, 1000, 3, sizeof(acl), acl));
    }
    for (unsigned which = 0; which < 2; ++which) {
        const unsigned char *name =
            (const unsigned char *)(which ? "sha256sum" : "dirname");
        size_t length = which ? 9 : 7;
        uint64_t phase = which ? 6 : 5;
        aether_zpl_node node = {0};
        aether_zpl_write_result out = {0};
        effects = 0;
        int code = aether_zpl_create_hash_executable(
            NULL, 2, 3, name, length, 1000, 1000, 1, 0, phase, &node, &out);
#ifdef AETHER_FS_PACKAGE_HASH_COLD
        assert(code == EROFS && !effects && !node.mode && !out.state);
#else
        assert(!code && effects == 1 && node.mode == (S_IFREG | 0700) &&
               out.state == 2);
#endif
        effects = 0;
        assert(aether_zpl_create_hash_executable(NULL, 2, 3, name, length, 1000,
                                                 1000, 1, 0, phase + 1, &node,
                                                 &out) == EINVAL);
        assert(aether_zpl_create_hash_executable(NULL, 2, 3, name, length, 0,
                                                 1000, 1, 0, phase, &node,
                                                 &out) == EINVAL);
        assert(aether_zpl_create_hash_executable(
                   NULL, 2, 3, (const unsigned char *)"input", 5, 1000, 1000, 1,
                   0, phase, &node, &out) == EINVAL);
        assert(!effects && !node.mode && !out.state);
    }
    return 0;
}
