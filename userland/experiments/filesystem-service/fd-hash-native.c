/* SPDX-License-Identifier: BSD-2-Clause */
#define _GNU_SOURCE
#include "fd-hash-native.h"
#include "fd-zsh-external.h"
#include "fd-libc.h"
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdlib.h>
#include <sys/stat.h>
#if defined(AEFD_RESCUE_PATHS) && defined(AEFD_RESCUE_SET)
#include <sys/sysmacros.h>
#endif
#include <unistd.h>
#ifdef AEFD_PACKAGE_QUERY
#include "fd-query-native.h"
#endif
#ifndef AEFD_PACKAGE_HASH
#error "hash native bindings require the closed hash profile"
#endif
static int result(int64_t status, int saved)
{
    if (status < 0) {
        errno = status >= -4095 ? (int)-status : EIO;
        return -1;
    }
    errno = saved;
    return (int)status;
}
static int64_t enter(struct aefd_startup **out)
{
    struct aefd_startup *boot = aefd_shell_external_startup();
    if (!boot || boot->phase != 2 || boot->context.state != 1 ||
        !boot->context.client.live)
        return -EBADF;
    if (boot->context.native.active || boot->context.native.busy)
        return -EBUSY;
    int64_t status = aefd_native_enter(&boot->context.native);
    if (!status)
        *out = boot;
    return status;
}
static int64_t exchange(struct aefd_startup *boot, unsigned operation,
                        const uint64_t args[4], const char *path,
                        struct aefd_reply *reply)
{
    size_t length = path ? strnlen(path, 256) : 0;
    if (path && (!length || length == 256))
        return -ENAMETOOLONG;
    int complete =
        aefd_client_exchange(&boot->context.client, operation, args,
                             (const unsigned char *)path, length, reply);
    return complete == 1 ? reply->status : complete == 0 ? -EINVAL : -EIO;
}
int aefd_hash_open(const char *path, int flags, mode_t mode)
{
#ifdef AEFD_PACKAGE_QUERY
    if (path && strcmp(path, "/dev/null"))
        return aefd_query_openat(AT_FDCWD, path, flags, mode);
#endif
    (void)mode;
    int saved = errno;
    if (!path)
        return result(-EFAULT, saved);
    struct aefd_startup *boot = NULL;
    int64_t status = enter(&boot);
    if (status)
        return result(status, saved);
    if (!strcmp(path, "/dev/null")) {
        int allowed =
            O_ACCMODE | O_NOCTTY | O_CLOEXEC | O_CREAT | O_TRUNC | O_LARGEFILE;
        if ((flags & ~allowed) || (flags & O_ACCMODE) > O_RDWR)
            status = -EOPNOTSUPP;
        else {
            status = -EMFILE;
            for (unsigned fd = 0; fd < 16; ++fd)
                if (boot->context.map.slots[fd].kind == AEFD_BIND_EMPTY) {
                    boot->context.map.slots[fd] = (struct aefd_binding){
                        AEFD_BIND_NULL,
                        (unsigned char)((flags & O_ACCMODE) == O_RDWR     ? 3
                                        : (flags & O_ACCMODE) == O_WRONLY ? 2
                                                                          : 1),
                        (unsigned char)!!(flags & O_CLOEXEC), 0};
                    status = fd;
                    break;
                }
        }
    } else if (flags & ~(O_NOCTTY | O_CLOEXEC | O_LARGEFILE))
        status = -EROFS;
    else {
        size_t length = strnlen(path, 256);
        status = length == 256
                     ? -ENAMETOOLONG
                     : aefd_session_open(&boot->context.session,
                                         (const unsigned char *)path, length,
                                         !!(flags & O_CLOEXEC));
    }
    aefd_native_leave(&boot->context.native);
    return result(status, saved);
}
int aefd_hash_access(const char *path, int mode)
{
#ifdef AEFD_PACKAGE_QUERY
    return aefd_query_accessat(AT_FDCWD, path, mode, 0);
#else
    int saved = errno;
    if (!path || mode & ~7)
        return result(-EINVAL, saved);
    struct aefd_startup *boot = NULL;
    int64_t status = enter(&boot);
    if (status)
        return result(status, saved);
    if (!strcmp(path, "/dev/null"))
        status = mode & X_OK ? -EACCES : 0;
    else {
        struct aefd_reply reply;
        const uint64_t args[4] = {(unsigned)mode, strnlen(path, 256), 0, 0};
        status = exchange(boot, 8, args, path, &reply);
    }
    aefd_native_leave(&boot->context.native);
    return result(status, saved);
#endif
}
int aefd_hash_chdir(const char *path)
{
    int saved = errno;
    if (!path)
        return result(-EFAULT, saved);
    struct aefd_startup *boot = NULL;
    int64_t status = enter(&boot);
    if (status)
        return result(status, saved);
    struct aefd_reply reply;
    const uint64_t args[4] = {0, strnlen(path, 256), 0, 0};
    status =
#ifndef AEFD_PACKAGE_QUERY
        boot->hash_role != 1 ? -EACCES :
#endif
        exchange(boot, 13, args, path, &reply);
    aefd_native_leave(&boot->context.native);
    return result(status, saved);
}
char *aefd_hash_getcwd(char *buffer, size_t size)
{
    int saved = errno;
    if (buffer && !size) {
        errno = EINVAL;
        return NULL;
    }
    struct aefd_startup *boot = NULL;
    int64_t status = enter(&boot);
    if (status) {
        (void)result(status, saved);
        return NULL;
    }
    struct aefd_reply reply;
    const uint64_t args[4] = {0};
    status = exchange(boot, 9, args, NULL, &reply);
    char local[256];
    if (!status) {
        if (reply.body < 2 || reply.body > sizeof local ||
            boot->context.workspace[0] != '/' ||
            boot->context.workspace[reply.body - 1])
            status = -EIO;
        else
            memcpy(local, boot->context.workspace, reply.body);
    }
    aefd_native_leave(&boot->context.native);
    if (status) {
        (void)result(status, saved);
        return NULL;
    }
    if (size && size < reply.body) {
        errno = ERANGE;
        return NULL;
    }
    char *out = buffer ? buffer : malloc(size ? size : reply.body);
    if (!out) {
        errno = ENOMEM;
        return NULL;
    }
    memcpy(out, local, reply.body);
    errno = saved;
    return out;
}
static int metadata(const char *path, int fd, struct stat *out, int directory, int nofollow)
{
#ifndef AEFD_PACKAGE_QUERY
    (void)directory;
    (void)nofollow;
#endif
    int saved = errno;
    if (!out)
        return result(-EFAULT, saved);
    struct aefd_startup *boot = NULL;
    int64_t status = enter(&boot);
    if (status)
        return result(status, saved);
    struct stat value = {0};
    struct aefd_binding binding;
    int local = 0;
    if (path && !strcmp(path, "/dev/null")) {
        local = 1;
        value.st_mode = S_IFCHR | 0600;
        value.st_dev = 2;
        value.st_ino = 1;
    } else if (!path) {
        status = aefd_session_binding(&boot->context.session, fd, &binding);
        if (!status && binding.kind == AEFD_BIND_NULL) {
            local = 1;
            value.st_mode = S_IFCHR | 0600;
            value.st_dev = 2;
            value.st_ino = 1;
        } else if (!status && binding.kind == AEFD_BIND_TERMINAL) {
            local = 1;
            value.st_mode = S_IFCHR | 0600;
            value.st_dev = 3;
            value.st_ino = 1;
        } else if (!status && binding.kind == AEFD_BIND_PIPE) {
            const struct aefd_native_source *source =
                &boot->context.native.sources[binding.selector];
            if (!source->reference)
                status = -EIO;
            else {
                local = 1;
                value.st_mode = S_IFIFO | 0600;
                value.st_dev = 4;
                value.st_ino = 1 + ((binding.selector - 3) / 2) * 16 +
                               ((source->reference >> 8) & 255);
            }
        } else if (!status && binding.kind != AEFD_BIND_FILE)
            status = -EOPNOTSUPP;
    }
    if (status) {
        aefd_native_leave(&boot->context.native);
        return result(status, saved);
    }
    if (local) {
#if defined(AEFD_RESCUE_INSPECT) && defined(AEFD_ZSH_HELPER_ENTRY)
        /* GNU cmp compares st_rdev for character devices. Keep the
         * terminal distinct from /dev/null, including descriptor aliases. */
        if (S_ISCHR(value.st_mode))
            value.st_rdev = value.st_dev;
#endif
        value.st_uid = value.st_gid = 1000;
        value.st_nlink = 1;
    } else {
        struct aefd_reply reply;
        uint64_t selector = 0;
#ifdef AEFD_PACKAGE_QUERY
        if (path) {
            if (directory == AT_FDCWD || path[0] == '/')
                selector = 16;
            else {
                status = aefd_session_binding(&boot->context.session, directory, &binding);
                if (!status && binding.kind != AEFD_BIND_FILE)
                    status = -ENOTDIR;
                if (!status)
                    selector = binding.selector;
            }
        }
#endif
        const uint64_t args[4] = {path ? selector : (uint64_t)binding.selector,
                                  path ? strnlen(path, 256) : 0, 0, 0};
        uint64_t selected[4];
        memcpy(selected, args, sizeof selected);
#ifdef AEFD_PACKAGE_QUERY
        selected[2] = path ? (unsigned)nofollow : 0;
#endif
        if (!status)
            status = exchange(boot, path ?
#ifdef AEFD_PACKAGE_QUERY
                21
#else
                10
#endif
                : 14, selected, path, &reply);
        if (!status) {
            const unsigned char *raw = boot->context.workspace;
            uint64_t mode = aefd_word(raw, 1), uid = aefd_word(raw, 3),
                     gid = aefd_word(raw, 4);
            if (reply.body != 112 || reply.result < 1 ||
                reply.result > AEFD_METADATA_INODE_MAX ||
                aefd_word(raw, 0) > INT64_MAX || mode > UINT_MAX ||
                uid > UINT_MAX || gid > UINT_MAX)
                status = -EIO;
            else {
                value.st_size = (off_t)aefd_word(raw, 0);
                value.st_mode = (mode_t)mode;
                value.st_nlink = (nlink_t)aefd_word(raw, 2);
                value.st_uid = (uid_t)uid;
                value.st_gid = (gid_t)gid;
                /* Stable inode names belong to this fixed Owner mount. They
                 * identify actual retained Nodes, never raw ZFS capability IDs.
                 */
                value.st_dev = 1;
                value.st_ino = (ino_t)reply.result;
                value.st_atim.tv_sec = (time_t)aefd_word(raw, 6);
                value.st_atim.tv_nsec = (long)aefd_word(raw, 7);
                value.st_mtim.tv_sec = (time_t)aefd_word(raw, 8);
                value.st_mtim.tv_nsec = (long)aefd_word(raw, 9);
                value.st_ctim.tv_sec = (time_t)aefd_word(raw, 10);
                value.st_ctim.tv_nsec = (long)aefd_word(raw, 11);
            }
        }
    }
    aefd_native_leave(&boot->context.native);
    if (!status)
        *out = value;
    return result(status, saved);
}
#if defined(AEFD_RESCUE_SET) && defined(AEFD_ZSH_HELPER_ENTRY)
/* GNU ls uses statx even for an ordinary pathname. Ask the same Owner as
 * fstatat; claim only the fields carried by that metadata contract. */
int statx(int fd, const char *path, int flags, unsigned mask, struct statx *out)
{
    (void)mask;
    if (!out || !path)
        return result(-EFAULT, errno);
    if (fd != AT_FDCWD || (flags & ~(AT_NO_AUTOMOUNT | AT_SYMLINK_NOFOLLOW)))
        return result(-EOPNOTSUPP, errno);
    struct stat value;
    if (fstatat(fd, path, &value, flags & AT_SYMLINK_NOFOLLOW))
        return -1;
#if defined(AEFD_RESCUE_PATHS)
    struct statx extended = {0};
    extended.stx_mask = STATX_TYPE | STATX_MODE | STATX_NLINK | STATX_UID |
                        STATX_GID | STATX_ATIME | STATX_MTIME | STATX_CTIME |
                        STATX_INO | STATX_SIZE;
    extended.stx_mode = value.st_mode;
    extended.stx_nlink = value.st_nlink;
    extended.stx_uid = value.st_uid;
    extended.stx_gid = value.st_gid;
    extended.stx_ino = value.st_ino;
    extended.stx_size = value.st_size;
    extended.stx_atime.tv_sec = value.st_atim.tv_sec;
    extended.stx_atime.tv_nsec = value.st_atim.tv_nsec;
    extended.stx_mtime.tv_sec = value.st_mtim.tv_sec;
    extended.stx_mtime.tv_nsec = value.st_mtim.tv_nsec;
    extended.stx_ctime.tv_sec = value.st_ctim.tv_sec;
    extended.stx_ctime.tv_nsec = value.st_ctim.tv_nsec;
    extended.stx_dev_major = major(value.st_dev);
    extended.stx_dev_minor = minor(value.st_dev);
    extended.stx_rdev_major = major(value.st_rdev);
    extended.stx_rdev_minor = minor(value.st_rdev);
    *out = extended;
    return 0;
#else
    return result(-EOPNOTSUPP, errno);
#endif
}
#endif
int stat(const char *path, struct stat *out)
{
    return path ? metadata(path, -1, out, AT_FDCWD, 0) : result(-EFAULT, errno);
}
int lstat(const char *path, struct stat *out) { return path ? metadata(path, -1, out, AT_FDCWD, 1) : result(-EFAULT, errno); }
int fstat(int fd, struct stat *out) { return metadata(NULL, fd, out, AT_FDCWD, 0); }
int fstatat(int fd, const char *path, struct stat *out, int flags)
{
    if (!path)
        return result(-EFAULT, errno);
    if ((flags & ~AT_SYMLINK_NOFOLLOW)
#ifndef AEFD_PACKAGE_QUERY
        || (fd != AT_FDCWD && path[0] != '/')
#endif
    )
        return result(-EOPNOTSUPP, errno);
    return metadata(path, -1, out, fd, !!(flags & AT_SYMLINK_NOFOLLOW));
}
#ifdef AEFD_PACKAGE_QUERY
#include "fd-query-native.inc"
#endif
