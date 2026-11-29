/* SPDX-License-Identifier: BSD-2-Clause */
/* Query-only libc entry points over the current process's bound FILE channel. */
#include <stdarg.h>
static mode_t query_mask = 0077;

mode_t umask(mode_t requested)
{
    mode_t previous = query_mask;
    query_mask = requested & 0777;
    return previous;
}

static int64_t query_directory(struct aefd_startup *boot, int directory, const char *path)
{
    if (directory == AT_FDCWD || (path && path[0] == '/'))
        return 16;
    struct aefd_binding binding;
    int64_t status = aefd_session_binding(&boot->context.session, directory, &binding);
    if (status)
        return status;
    return binding.kind == AEFD_BIND_FILE ? binding.selector : -ENOTDIR;
}

int aefd_query_openat(int directory, const char *path, int flags, mode_t mode)
{
    int saved = errno;
    if (!path)
        return result(-EFAULT, saved);
    const int allowed = O_ACCMODE | O_CREAT | O_EXCL | O_TRUNC | O_APPEND |
                        O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW | O_NOCTTY | O_LARGEFILE;
#ifdef AEFD_PACKAGE_IMPORT
    /* Pinned cp passes source st_mode. Strip only the expected regular tag
     * for creation; the ordinary permission check below still rejects every
     * special or unknown bit, and the Owner retains its 0600 policy. */
    if ((flags & O_CREAT) && (mode & S_IFMT) == S_IFREG)
        mode &= ~(mode_t)S_IFREG;
#endif
    if ((flags & ~allowed) || (flags & O_ACCMODE) > O_RDWR ||
        ((flags & O_EXCL) && !(flags & O_CREAT)) || (mode & ~0777U))
        return result(-EOPNOTSUPP, saved);
    unsigned encoded = (flags & O_ACCMODE) == O_RDWR ? 3 :
                       (flags & O_ACCMODE) == O_WRONLY ? 2 : 1;
    if (flags & O_CREAT) encoded |= 4;
    if (flags & O_EXCL) encoded |= 8;
    if (flags & O_TRUNC) encoded |= 16;
    if (flags & O_APPEND) encoded |= 32;
    if (flags & O_CLOEXEC) encoded |= 64;
    if (flags & O_DIRECTORY) encoded |= 128;
    struct aefd_startup *boot = NULL;
    int64_t status = enter(&boot);
    if (status)
        return result(status, saved);
    int64_t selector = query_directory(boot, directory, path);
    size_t length = strnlen(path, 256);
    status = selector < 0 ? selector : length == 256 ? -ENAMETOOLONG :
        aefd_table_query_open(&boot->context.map, &boot->context.client,
            (unsigned)selector, (const unsigned char *)path, length, encoded,
            flags & O_CREAT ? mode & ~query_mask : 0);
    aefd_native_leave(&boot->context.native);
    return result(status, saved);
}

int openat(int directory, const char *path, int flags, ...)
{
    mode_t mode = 0;
    if (flags & O_CREAT) {
        va_list arguments;
        va_start(arguments, flags);
        mode = va_arg(arguments, mode_t);
        va_end(arguments);
    }
    return aefd_query_openat(directory, path, flags, mode);
}

int creat(const char *path, mode_t mode)
{
    return aefd_query_openat(AT_FDCWD, path, O_WRONLY | O_CREAT | O_TRUNC, mode);
}

static int query_path_operation(unsigned operation, int directory,
                                const char *path, unsigned options)
{
    int saved = errno;
    if (!path)
        return result(-EFAULT, saved);
    struct aefd_startup *boot = NULL;
    int64_t status = enter(&boot);
    if (status)
        return result(status, saved);
    int64_t selector = query_directory(boot, directory, path);
    struct aefd_reply reply;
    const uint64_t args[4] = {selector < 0 ? 16 : (uint64_t)selector,
                               strnlen(path, 256), options, 0};
    status = selector < 0 ? selector : exchange(boot, operation, args, path, &reply);
    aefd_native_leave(&boot->context.native);
    return result(status, saved);
}

int mkdirat(int directory, const char *path, mode_t mode)
{
#ifdef AEFD_PACKAGE_IMPORT
    /* Recursive cp similarly preserves the source directory's type tag. */
    if ((mode & S_IFMT) == S_IFDIR)
        mode &= ~(mode_t)S_IFDIR;
#endif
    if (mode & ~0777U)
        return result(-EOPNOTSUPP, errno);
    return query_path_operation(19, directory, path, mode & ~query_mask);
}
int mkdir(const char *path, mode_t mode) { return mkdirat(AT_FDCWD, path, mode); }
int unlinkat(int directory, const char *path, int flags)
{
    if (flags & ~AT_REMOVEDIR)
        return result(-EOPNOTSUPP, errno);
    return query_path_operation(20, directory, path, !!(flags & AT_REMOVEDIR));
}
int unlink(const char *path) { return unlinkat(AT_FDCWD, path, 0); }
int rmdir(const char *path) { return unlinkat(AT_FDCWD, path, AT_REMOVEDIR); }

#ifdef AEFD_PACKAGE_IMPORT
int fchmodat(int directory, const char *path, mode_t mode, int flags)
{
    if (flags || (mode != 0644 && mode != 0755))
        return result(-EOPNOTSUPP, errno);
    return query_path_operation(25, directory, path, mode);
}

int chmod(const char *path, mode_t mode)
{
    return fchmodat(AT_FDCWD, path, mode, 0);
}

int renameat(int source, const char *from, int destination, const char *to)
{
    int saved = errno;
    if (!from || !to)
        return result(-EFAULT, saved);
    size_t first = strnlen(from, 256), second = strnlen(to, 256);
    if (!first || !second || first == 256 || second == 256)
        return result(-ENAMETOOLONG, saved);
    unsigned char body[510];
    memcpy(body, from, first);
    memcpy(body + first, to, second);
    struct aefd_startup *boot = NULL;
    int64_t status = enter(&boot);
    if (status)
        return result(status, saved);
    int64_t from_selector = query_directory(boot, source, from);
    int64_t to_selector = query_directory(boot, destination, to);
    if (from_selector < 0 || to_selector < 0) {
        status = from_selector < 0 ? from_selector : to_selector;
    } else {
        const uint64_t args[4] = {
            (uint64_t)from_selector, first + second,
            (uint64_t)to_selector << 8 | first, 0,
        };
        struct aefd_reply reply;
        int complete = aefd_client_exchange(&boot->context.client, 26, args,
                                             body, first + second, &reply);
        status = complete == 1 ? reply.status : complete == 0 ? -EINVAL : -EIO;
    }
    aefd_native_leave(&boot->context.native);
    return result(status, saved);
}

int rename(const char *from, const char *to)
{
    return renameat(AT_FDCWD, from, AT_FDCWD, to);
}
#endif

int aefd_query_accessat(int directory, const char *path, int mode, int flags)
{
    if (mode & ~7 || flags)
        return result(-EOPNOTSUPP, errno);
    return query_path_operation(22, directory, path, (unsigned)mode);
}
int faccessat(int directory, const char *path, int mode, int flags)
{
    return aefd_query_accessat(directory, path, mode, flags);
}

static int64_t query_fd_operation(unsigned operation, int fd, struct aefd_startup **out,
                                 size_t count, struct aefd_reply *reply)
{
    struct aefd_startup *boot = NULL;
    int64_t status = enter(&boot);
    if (status)
        return status;
    *out = boot;
    struct aefd_binding binding;
    status = aefd_session_binding(&boot->context.session, fd, &binding);
    if (!status && binding.kind != AEFD_BIND_FILE)
        status = -ENOTDIR;
    if (!status) {
        const uint64_t args[4] = {binding.selector, count, 0, 0};
        status = exchange(boot, operation, args, NULL, reply);
    }
    return status;
}

int fchdir(int fd)
{
    int saved = errno;
    struct aefd_startup *boot = NULL;
    struct aefd_reply reply;
    int64_t status = query_fd_operation(23, fd, &boot, 0, &reply);
    if (boot)
        aefd_native_leave(&boot->context.native);
    return result(status, saved);
}

int64_t aefd_query_getfl(int fd)
{
    struct aefd_startup *boot = NULL;
    struct aefd_reply reply;
    int64_t status = query_fd_operation(24, fd, &boot, 0, &reply);
    if (!status) {
        uint64_t flags = reply.result;
        status = (flags & 3) == 3 ? O_RDWR : (flags & 2) ? O_WRONLY : O_RDONLY;
        if (flags & 32) status |= O_APPEND;
        if (flags & 128) status |= O_DIRECTORY;
    }
    if (boot)
        aefd_native_leave(&boot->context.native);
    return status;
}

long aefd_query_raw_getdents(int fd, void *buffer, size_t capacity)
{
    if (!buffer && capacity)
        return -EFAULT;
    if (capacity > AEFD_READ_MAX)
        capacity = AEFD_READ_MAX;
    struct aefd_startup *boot = NULL;
    struct aefd_reply reply;
    int64_t status = query_fd_operation(18, fd, &boot, capacity, &reply);
    if (!status) {
        const unsigned char *raw = boot->context.workspace;
        size_t at = 0;
        while (at < reply.body) {
            if (reply.body - at < 24) { status = -EIO; break; }
            size_t length = raw[at + 16] | (size_t)raw[at + 17] << 8;
            if (length < 24 || length % 8 || length > reply.body - at ||
                !aefd_word(raw + at, 0) || raw[at + 18] > 15) {
                status = -EIO; break;
            }
            size_t name = strnlen((const char *)raw + at + 19, length - 19);
            if (!name || name > 255 || name == length - 19 ||
                memchr(raw + at + 19, '/', name)) {
                status = -EIO; break;
            }
            for (size_t i = 19 + name; i < length; ++i)
                if (raw[at + i]) status = -EIO;
            if (status) break;
            at += length;
        }
        if (!status) {
            if (reply.body) memcpy(buffer, raw, reply.body);
            status = (int64_t)reply.body;
        } else {
            aefd_client_abort(&boot->context.client);
        }
    }
    if (boot)
        aefd_native_leave(&boot->context.native);
    return (long)status;
}
