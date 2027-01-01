/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual ACL construction and comparison with local OpenZFS ABI constants.
 * This does not exercise DMU mutation, disk decoding or persistence. */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#define ACE_ACCESS_ALLOWED_ACE_TYPE 0
#define ACE_OWNER 1
#define ACE_GROUP 2
#define ACE_IDENTIFIER_GROUP 4
#define ACE_EVERYONE 8
#define ACE_READ_ATTRIBUTES (1U << 0)
#define ACE_READ_NAMED_ATTRS (1U << 1)
#define ACE_READ_ACL (1U << 2)
#define ACE_SYNCHRONIZE (1U << 3)
#define ACE_READ_DATA (1U << 4)
#define ACE_WRITE_DATA (1U << 5)
#define ACE_APPEND_DATA (1U << 6)
#define ACE_WRITE_ATTRIBUTES (1U << 7)
#define ACE_WRITE_NAMED_ATTRS (1U << 8)
#define ACE_WRITE_ACL (1U << 9)
#define ACE_WRITE_OWNER (1U << 10)
#define ACE_EXECUTE (1U << 11)
#define ACE_DELETE_CHILD (1U << 12)
#define ZFS_IMMUTABLE (1ULL << 0)
#define ZFS_APPENDONLY (1ULL << 1)
#define ZFS_READONLY (1ULL << 2)
#define ZFS_XATTR (1ULL << 3)
#define ZFS_INHERIT_ACE (1ULL << 4)
#define ZFS_PROJINHERIT (1ULL << 5)
#define ZFS_ACL_TRIVIAL (1ULL << 8)
#define ZFS_ACL_PROTECTED (1ULL << 9)
typedef struct { uint16_t type, flags; uint32_t mask; } zfs_ace_hdr_t;
#include "zpl-import-acl.inc"
int main(void)
{
    zfs_ace_hdr_t acl[3];
    uint64_t flags = ZFS_ACL_TRIVIAL | ZFS_ACL_PROTECTED;
    assert(!import_acl_prepare(S_IFDIR | 0700, acl));
    assert((acl[0].mask & (ACE_EXECUTE | ACE_DELETE_CHILD)) ==
           (ACE_EXECUTE | ACE_DELETE_CHILD));
    assert(!(acl[1].mask & (ACE_READ_DATA | ACE_EXECUTE)));
    assert(!import_acl_matches(S_IFDIR | 0700, flags, 1000, 1000, 3, sizeof acl, acl));
#ifdef AETHER_RESCUE_DIRS
    assert(!import_acl_prepare(S_IFDIR | 0755, acl));
    assert((acl[1].mask & (ACE_READ_DATA | ACE_EXECUTE)) == (ACE_READ_DATA | ACE_EXECUTE));
    assert((acl[2].mask & (ACE_READ_DATA | ACE_EXECUTE)) == (ACE_READ_DATA | ACE_EXECUTE));
    assert(!import_acl_matches(S_IFDIR | 0755, flags, 1000, 1000, 3, sizeof acl, acl));
    assert(import_acl_matches(S_IFDIR | 0755, flags, 0, 1000, 3, sizeof acl, acl) == EACCES);
    assert(import_acl_matches(S_IFDIR | 0755, flags, 1000, 1000, 2, sizeof acl, acl) == EACCES);
    assert(import_acl_matches(S_IFDIR | 0755, flags | ZFS_IMMUTABLE, 1000, 1000, 3, sizeof acl, acl) == EACCES);
    acl[1].mask |= ACE_WRITE_DATA;
    assert(import_acl_matches(S_IFDIR | 0755, flags, 1000, 1000, 3, sizeof acl, acl) == EACCES);
#else
    assert(import_acl_prepare(S_IFDIR | 0755, acl) == EACCES);
#endif
    for (unsigned mode = 0; mode <= 0777; ++mode)
        if (mode != 0700 && mode != 0755)
            assert(import_acl_prepare(S_IFDIR | mode, acl) == EACCES);
    assert(import_acl_prepare(S_IFDIR | 04755, acl) == EACCES);
    assert(!import_acl_prepare(S_IFREG | 0600, acl));
    assert(!import_acl_prepare(S_IFREG | 0644, acl));
    assert(!import_acl_prepare(S_IFREG | 0700, acl));
    assert(!import_acl_prepare(S_IFREG | 0755, acl));
}
