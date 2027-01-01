/* SPDX-License-Identifier: BSD-2-Clause */
/* Closed import modes, shared by the mutator and actual metadata observation. */
#ifndef AETHER_ZPL_IMPORT_ACL
#define AETHER_ZPL_IMPORT_ACL
static int import_acl_prepare(uint64_t mode, zfs_ace_hdr_t acl[3])
{
    int directory = mode == (S_IFDIR | 0700);
#ifdef AETHER_RESCUE_DIRS
    directory = directory || mode == (S_IFDIR | 0755);
#endif
    if (!directory && mode != (S_IFREG | 0600) &&
        mode != (S_IFREG | 0644) && mode != (S_IFREG | 0700) &&
        mode != (S_IFREG | 0755))
        return EACCES;
    uint32_t common = ACE_READ_ATTRIBUTES | ACE_READ_NAMED_ATTRS |
                      ACE_READ_ACL | ACE_SYNCHRONIZE;
    acl[0] = (zfs_ace_hdr_t){ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_OWNER,
        common | ACE_READ_DATA | ACE_WRITE_DATA | ACE_APPEND_DATA |
        ACE_WRITE_ATTRIBUTES | ACE_WRITE_NAMED_ATTRS | ACE_WRITE_ACL |
        ACE_WRITE_OWNER | (mode & 0100 ? ACE_EXECUTE : 0) |
        (directory ? ACE_DELETE_CHILD : 0)};
    acl[1] = (zfs_ace_hdr_t){ACE_ACCESS_ALLOWED_ACE_TYPE,
        ACE_GROUP | ACE_IDENTIFIER_GROUP,
        common | (mode & 0040 ? ACE_READ_DATA : 0) |
        (mode & 0010 ? ACE_EXECUTE : 0)};
    acl[2] = (zfs_ace_hdr_t){ACE_ACCESS_ALLOWED_ACE_TYPE, ACE_EVERYONE,
        common | (mode & 0004 ? ACE_READ_DATA : 0) |
        (mode & 0001 ? ACE_EXECUTE : 0)};
    return 0;
}

static int import_acl_matches(uint64_t mode, uint64_t flags, uint64_t uid,
                              uint64_t gid, uint64_t count, int bytes,
                              const zfs_ace_hdr_t acl[3])
{
    zfs_ace_hdr_t expected[3];
    if (uid != 1000 || gid != 1000 || count != 3 ||
        bytes != 3 * (int)sizeof(*acl) ||
        (flags & (ZFS_ACL_TRIVIAL | ZFS_ACL_PROTECTED)) !=
            (ZFS_ACL_TRIVIAL | ZFS_ACL_PROTECTED) ||
        (flags & (ZFS_INHERIT_ACE | ZFS_PROJINHERIT | ZFS_IMMUTABLE |
                  ZFS_APPENDONLY | ZFS_READONLY | ZFS_XATTR)) ||
        import_acl_prepare(mode, expected))
        return EACCES;
    return memcmp(acl, expected, sizeof(expected)) ? EACCES : 0;
}
#endif
