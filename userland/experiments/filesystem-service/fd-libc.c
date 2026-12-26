/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-libc.h"
#include <errno.h>
#ifdef AEFD_PACKAGE_QUERY
#include "fd-query-native.h"
#endif
_Static_assert(O_RDONLY == 0 && FD_CLOEXEC == 1, "selected libc FD constants");
int64_t aefd_libc_isatty(struct aefd_context *c, int fd)
{
    struct aefd_binding binding;
    unsigned rights;
    int64_t status = aefd_context_describe(c, fd, &binding, &rights);
    if (status)
        return status;
    return binding.kind == AEFD_BIND_TERMINAL
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
                   || binding.kind == AEFD_BIND_DUPLEX_TERMINAL
#endif
               ? 1
               : -ENOTTY;
}
int64_t aefd_libc_open(struct aefd_context *c, const char *path, int flags)
{
    if (!path)
        return -EFAULT;
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
    if (!strcmp(path, "/dev/tty")) {
        if ((flags & ~(O_RDWR | O_NOCTTY | O_CLOEXEC)) ||
            (flags & O_ACCMODE) != O_RDWR)
            return -EOPNOTSUPP;
        return aefd_context_open_duplex(c, !!(flags & O_CLOEXEC));
    }
#endif
#if defined(AEFD_ZSH_HOME_WRITE_BINDINGS) && defined(AEFD_ZSH_HELPER_ENTRY)
    if (!strcmp(path, "/home/probe")) {
        if ((flags & ~(O_WRONLY | O_CLOEXEC)) ||
            (flags & O_ACCMODE) != O_WRONLY)
            return -EOPNOTSUPP;
        return aefd_context_open_home_write(c, (const unsigned char *)path, 11,
                                            !!(flags & O_CLOEXEC));
    }
#endif
    if (flags & ~O_CLOEXEC)
        return -EOPNOTSUPP;
    size_t length = 0;
    while (length < 256 && path[length]) {
#if !defined(AEFD_PATH_WIRE) && !defined(AEFD_ZSH_FILESYSTEM_BINDINGS)
        if (path[length] == '/')
            return -EOPNOTSUPP;
#endif
        ++length;
    }
    if (length == 256)
        return -ENAMETOOLONG;
    return aefd_context_open(c, (const unsigned char *)path, length,
                             !!(flags & O_CLOEXEC));
}
int64_t aefd_libc_fcntl(struct aefd_context *c, int fd, int command,
                        int argument)
{
    switch (command) {
#if defined(AEFD_TERMINAL_BINDINGS) || defined(AEFD_DESKTOP)
    case F_GETFL:
    case F_SETFL: {
        struct aefd_binding binding;
        unsigned rights;
        int64_t status = aefd_context_describe(c, fd, &binding, &rights);
        if (status)
            return status;
#ifdef AEFD_PACKAGE_QUERY
        if (binding.kind == AEFD_BIND_FILE) {
            int64_t flags = aefd_query_getfl(fd);
            if (flags < 0 || command == F_GETFL)
                return flags;
            return !(argument & ~(O_ACCMODE | O_DIRECTORY | O_APPEND)) &&
                   (argument & O_APPEND) == (flags & O_APPEND) ? 0 : -EOPNOTSUPP;
        }
#endif
        int access = rights == 1 ? O_RDONLY : O_WRONLY;
#ifdef AEFD_DESKTOP
        if (binding.kind == AEFD_BIND_PIPE) {
            /* This closed image's Owner completes Pending pipe requests with
             * EAGAIN. Status is immutable and shared by inherited aliases. */
            if (command == F_GETFL)
                return access | O_NONBLOCK;
            return (argument & O_NONBLOCK) &&
                           !(argument & ~(O_ACCMODE | O_NONBLOCK)) &&
                           ((argument & O_ACCMODE) == 0 ||
                            (argument & O_ACCMODE) == access)
                       ? 0
                       : -EOPNOTSUPP;
        }
#endif
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
        if (rights == 3)
            access = O_RDWR;
#endif
        if (command == F_GETFL)
            return access;
        /* No mutable status flags are implemented. In particular NONBLOCK
         * would lie while the owner retains EAGAIN as Pending. */
        return argument == 0 || argument == access ? 0 : -EOPNOTSUPP;
    }
#endif
    case F_GETFD:
        return aefd_context_flags(c, fd);
    case F_SETFD:
        if (argument & ~FD_CLOEXEC)
            return -EINVAL;
        return aefd_context_set_flags(c, fd, argument);
    case F_DUPFD:
    case F_DUPFD_CLOEXEC:
        return aefd_context_dup(c, fd, argument, command == F_DUPFD_CLOEXEC);
    default:
        return -EOPNOTSUPP;
    }
}
int64_t aefd_libc_io(struct aefd_context *c, uint64_t op, uint64_t fd,
                     uintptr_t pointer, uint64_t count)
{
    if (op != 0 && op != 1 && op != 3)
        return -ENOSYS;
    if (fd >= 16)
        return -EBADF;
    if (op == 3)
        return aefd_context_close(c, (int)fd);
    if (count && !pointer)
        return -EFAULT;
    size_t bounded = count > AEFD_READ_MAX ? AEFD_READ_MAX : (size_t)count;
    return op == 0 ? aefd_context_read(c, (int)fd, (unsigned char *)pointer,
                                       bounded)
                   : aefd_context_write(
                         c, (int)fd, (const unsigned char *)pointer, bounded);
}

#ifdef AEFD_TERMINAL_MODE_BINDINGS
_Static_assert(sizeof(struct termios) == 60 &&
                   offsetof(struct termios, c_cc) == 17 &&
                   offsetof(struct termios, __c_ispeed) == 52,
               "pinned musl termios layout");
static struct termios immediate_termios(unsigned bits)
{
    struct termios value = {0};
    value.c_iflag = bits & 1 ? ICRNL : 0;
#ifdef AEFD_TERMINAL_SIGNAL_BINDINGS
    if (bits & 2) {
        value.c_lflag = ISIG;
        value.c_cc[VINTR] = 3;
    }
#endif
#ifdef AEFD_TERMINAL_CANONICAL_BINDINGS
    if (bits == 7 || bits == 11) {
        value.c_iflag = ICRNL | (bits == 11 ? INLCR : 0);
        value.c_oflag = OPOST | ONLCR;
        value.c_lflag = ISIG | ECHOE | ECHOK | (bits == 7 ? ICANON | ECHO : 0);
        value.c_cc[VERASE] = 127;
        value.c_cc[VKILL] = 21;
        value.c_cc[VEOF] = 4;
    }
#endif
    value.c_cflag = B115200 | ((tcflag_t)B115200 << 16) | CS8 | CREAD | CLOCAL;
    value.c_cc[VMIN] = 1;
    value.__c_ispeed = B115200;
    value.__c_ospeed = B115200;
    return value;
}
int64_t aefd_libc_tcgetattr(struct aefd_context *c, int fd, struct termios *out)
{
    if (!out)
        return -EFAULT;
    unsigned bits;
    int64_t result = aefd_context_mode(c, fd, 0x10, 0, 0, &bits);
    if (!result)
        *out = immediate_termios(bits);
    return result;
}
int64_t aefd_libc_tcsetattr(struct aefd_context *c, int fd, int action,
                            const struct termios *value)
{
    if (!value)
        return -EFAULT;
    if (action != TCSANOW && action != TCSADRAIN)
        return -EOPNOTSUPP;
    unsigned selected = !!(value->c_iflag & ICRNL);
#ifdef AEFD_TERMINAL_SIGNAL_BINDINGS
    selected |= (unsigned)!!(value->c_lflag & ISIG) << 1;
#endif
#ifdef AEFD_TERMINAL_CANONICAL_BINDINGS
    if (value->c_lflag & ICANON)
        selected = 7;
    else if (value->c_iflag & INLCR)
        selected = 11;
#endif
    struct termios expected = immediate_termios(selected);
    if (value->c_iflag != expected.c_iflag ||
        value->c_oflag != expected.c_oflag ||
        value->c_cflag != expected.c_cflag ||
        value->c_lflag != expected.c_lflag || value->c_line ||
        memcmp(value->c_cc, expected.c_cc, NCCS) ||
        value->__c_ispeed != expected.__c_ispeed ||
        value->__c_ospeed != expected.__c_ospeed)
        return -EOPNOTSUPP;
    unsigned bits;
    return aefd_context_mode(c, fd, 0x11, (unsigned)action, selected, &bits);
}
#endif
