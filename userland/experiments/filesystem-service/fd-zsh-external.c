/* SPDX-License-Identifier: BSD-2-Clause */
#define _POSIX_C_SOURCE 200809L
#include "fd-zsh-external.h"
#include "fd-libc.h"
#ifdef AEFD_PACKAGE_HASH
#include "fd-hash-native.h"
#endif
#ifdef AEFD_ZSH_PROCESS_BINDINGS
#include "fd-fork-stage.h"
#endif
#include <errno.h>
#include <limits.h>
#include <signal.h>
#ifdef AEFD_DEVELOPMENT
#include <sys/stat.h>
#endif
#include <string.h>
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
#include <stdlib.h>
#include <unistd.h>
#endif
#if !defined(AEFD_TERMINAL_CANONICAL_BINDINGS) ||                              \
    !defined(AEFD_EXTERNAL_STARTUP)
#error "current Zsh entry requires canonical external startup"
#endif
#if (!defined(AEFD_ZSH_PROCESS_BINDINGS) &&                                    \
     (defined(AEFD_FORK_BINDINGS) || defined(AEFD_EXEC_BINDINGS))) ||          \
    defined(AEFD_EXEC_WIRE) || defined(AEFD_DUP2_WIRE) ||                      \
    defined(AEFD_WRITE_WIRE) || defined(AEFD_CWD_WIRE)
#error "current Zsh entry excludes historical process/provider selections"
#endif
extern int __real_main(int, char **);
_Noreturn void __real__exit(int);
_Noreturn void __wrap__Exit(int);
_Noreturn void __wrap__Exit(int status) { __wrap__exit(status); }
/* Internal borrows point into this object. Never move/reset/reinitialize it. */
#ifdef AEFD_ZSH_PROCESS_BINDINGS
static struct aefd_fork process;
#define startup process.boot
struct aefd_fork *aefd_shell_fork_context(void) { return &process; }
#else
static struct aefd_startup startup;
#endif
static _Thread_local unsigned entry_fresh = 1;
struct aefd_startup *aefd_shell_external_startup(void) { return &startup; }
#ifdef AEFD_ZSH_PROCESS_BINDINGS
int aefd_zsh_tls_valid(void) { return entry_fresh == 0; }
int64_t aefd_zsh_admit(void)
{
    if (entry_fresh != 1)
        return -16;
    entry_fresh = 0;
    return aefd_startup_native(&startup);
}
#endif
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
static size_t path_length(const char *);
static int entry_path(const char *);
#endif
static int live(void)
{
    return !entry_fresh && startup.phase == 2 && startup.context.state == 1 &&
           startup.context.session.initialized && startup.context.client.live &&
           !startup.context.native.retired;
}
#ifdef AEFD_ZSH_DIAGNOSTIC
extern int __real_tgetent(char *, const char *);
extern int zleactive;
/* Lock-free sticky observations also preserve a failure recorded by reentry. */
static unsigned diagnostic_observations;
_Static_assert(sizeof(diagnostic_observations) == 4 &&
                   __atomic_always_lock_free(sizeof(diagnostic_observations),
                                             0),
               "diagnostic requires one lock-free four-byte ordinary word");
int __wrap_tgetent(char *buffer, const char *name)
{
    int result = __real_tgetent(buffer, name);
    __atomic_fetch_or(&diagnostic_observations, result == 1 ? 1U : 2U,
                      __ATOMIC_RELAXED);
    return result;
}
static int diagnostic_tty(unsigned long fd)
{
    if (!live() || fd >= AEFD_BINDINGS_COUNT ||
        startup.context.map.generation != startup.context.client.generation)
        return 0;
    struct aefd_binding slot = startup.context.map.slots[fd];
    const struct aefd_native_source *source =
        &startup.context.native.sources[0];
    return !slot.selector && aefd_binding_valid(slot) &&
           (slot.kind == AEFD_BIND_TERMINAL ||
            slot.kind == AEFD_BIND_DUPLEX_TERMINAL) &&
           source->reference == UINT32_C(0x7a000001) && !source->selector &&
           source->rights == 1 && source->bound == 16;
}
int aether_zsh_diagnostic_status(int status)
{
    return status == 0 && __atomic_load_n(&diagnostic_observations,
                                          __ATOMIC_RELAXED) != 5U
               ? 144
               : status;
}
#endif
long __aether_io(unsigned long operation, unsigned long fd,
                 unsigned long pointer, unsigned long count)
{
    if (!live() || fd >= 16)
        return -EBADF;
    int saved = errno;
#ifdef AEFD_ZSH_DIAGNOSTIC
    int zle_read = operation == 0 && zleactive == 1 && diagnostic_tty(fd);
#endif
    int64_t result;
    if (operation == 32)
        result = pointer || count
                     ? -EINVAL
                     : aefd_context_dup(&startup.context, (int)fd, 0, 0);
    else if (operation == 33) {
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
        result = pointer >= 16 || count
                     ? -EINVAL
                     : aefd_context_note_replace(&startup.context, (int)fd,
                                                 (int)pointer);
        if (!startup.context.client.live)
            __wrap__exit(141);
#else
        result = -EOPNOTSUPP;
#endif
    } else
        result = aefd_libc_io(&startup.context, operation, fd,
                              (uintptr_t)pointer, count);
#ifdef AEFD_ZSH_DIAGNOSTIC
    if (zle_read && result > 0 && zleactive == 1 && diagnostic_tty(fd))
        __atomic_fetch_or(&diagnostic_observations, 4U, __ATOMIC_RELAXED);
#endif
    errno = saved;
    return (long)(result < -4095 ? -EIO : result);
}
static long libc_result(int64_t result, int saved)
{
    if (result < 0) {
        errno = result >= -4095 ? (int)-result : EIO;
        return -1;
    }
    errno = saved;
    return (long)result;
}
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
static mode_t note_umask = 0077;
mode_t aether_zsh_umask(mode_t requested)
{
    mode_t previous = note_umask;
    note_umask = requested & 0777;
    return previous;
}
#endif
#ifdef AEFD_DEVELOPMENT
#ifdef AEFD_DEVELOPMENT_DESKTOP
int aether_zsh_graphical(void)
{
    return aefd_graphical_tty(&startup);
}
#endif
static int interactive_shell(void)
{
    return startup.identity.slot == 1
#ifdef AEFD_DEVELOPMENT_DESKTOP
           || aefd_graphical_tty(&startup)
#endif
        ;
}
#endif
int aether_zsh_open(const char *path, int flags, mode_t mode)
{
#ifdef AEFD_DEVELOPMENT
    /* The controlling terminal aliases the held input and output pair.
     * Never forward its name to the package or home grant. */
    if (path && !strcmp(path, "/dev/tty")) {
        int saved = errno;
        int64_t result = live() && interactive_shell()
                             ? aefd_libc_open(&startup.context, path,
                                              flags & ~O_LARGEFILE)
                             : -EACCES;
        return (int)libc_result(result, saved);
    }
#endif
#ifdef AEFD_PACKAGE_HASH
    return aefd_hash_open(path, flags, mode);
#endif
    (void)mode; /* Only the admitted parent creation path consumes mode. */
    int saved = errno;
    /* On this x86_64 target O_LARGEFILE is the musl syscall shim's no-op bit,
     * not a request for additional descriptor rights. All other flags remain
     * subject to the existing readonly/terminal admission checks. */
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
    size_t length = path_length(path);
    if (!path || !length)
        return (int)libc_result(-EFAULT, saved);
    if (length == 256)
        return (int)libc_result(-ENAMETOOLONG, saved);
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
    if (!strcmp(path, AEFD_HOME_PROFILE_PATH)
#ifdef AEFD_ZSH_OPERATOR_NOTE_BINDINGS
        || !strcmp(path, AEFD_NOTE_CREATE_PATH)
#endif
#ifdef AEFD_ZSH_HOME_CWD_BINDINGS
        || !strcmp(path, ".zprofile")
#endif
    ) {
#ifdef AEFD_ZSH_HELPER_ENTRY
        return (int)libc_result(-EACCES, saved);
#else
        int admitted = flags & ~O_LARGEFILE;
        if (!live())
            return (int)libc_result(-EBADF, saved);
#ifdef AEFD_ZSH_OPERATOR_NOTE_BINDINGS
        int scratch = !strcmp(path, AEFD_NOTE_CREATE_PATH);
        if (scratch && startup.identity.slot != 1)
            return (int)libc_result(-EACCES, saved);
        if (scratch && (admitted & O_CREAT)) {
#elif !defined(AEFD_ZSH_HOME_CWD_BINDINGS)
        if (admitted & O_CREAT) {
#endif
#if defined(AEFD_ZSH_OPERATOR_NOTE_BINDINGS) ||                                \
    !defined(AEFD_ZSH_HOME_CWD_BINDINGS)
            unsigned effective = (unsigned)mode & ~(unsigned)note_umask;
            int allowed = O_WRONLY | O_CREAT | O_EXCL | O_NOCTTY | O_CLOEXEC;
            if ((admitted & ~allowed) ||
                (admitted & (O_WRONLY | O_CREAT | O_EXCL)) !=
                    (O_WRONLY | O_CREAT | O_EXCL) ||
                ((unsigned)mode & ~0777U) || effective != 0600)
                return (int)libc_result(-EOPNOTSUPP, saved);
            return (int)libc_result(
                aefd_context_create_note(&startup.context,
                                         (const unsigned char *)path, length,
                                         !!(admitted & O_CLOEXEC), effective),
                saved);
        }
#endif
        if (admitted & ~(O_NOCTTY | O_CLOEXEC))
            return (int)libc_result(-EOPNOTSUPP, saved);
        return (int)libc_result(
            aefd_context_open(&startup.context, (const unsigned char *)path,
                              length, !!(admitted & O_CLOEXEC)),
            saved);
#endif
    }
#endif
    if (strcmp(path, "/dev/tty") && !entry_path(path)
#if defined(AEFD_ZSH_HOME_WRITE_BINDINGS) && defined(AEFD_ZSH_HELPER_ENTRY)
        && strcmp(path, "/home/probe")
#endif
    )
#ifdef AEFD_ZSH_LOGIN_STARTUP_BINDINGS
        return (int)libc_result(-EACCES, saved);
#else
        return (int)libc_result(-ENOENT, saved);
#endif
#endif
    int64_t result =
        live() ? aefd_libc_open(&startup.context, path, flags & ~O_LARGEFILE)
               : -EBADF;
    return (int)libc_result(result, saved);
}
long aether_zsh_raw_fcntl(int fd, int command, int argument)
{
    int saved = errno;
    int64_t result =
        live() ? aefd_libc_fcntl(&startup.context, fd, command, argument)
               : -EBADF;
    errno = saved;
    return result < -4095 ? -EIO : (long)result;
}
long aether_zsh_raw_close(int fd)
{
    return __aether_io(3, (unsigned long)fd, 0, 0);
}
off_t aether_zsh_seek(int fd, off_t offset, int whence)
{
    int saved = errno;
    int64_t result =
        live() ? aefd_context_seek(&startup.context, fd, offset, whence)
               : -EBADF;
    return (off_t)libc_result(result, saved);
}
static int outside_context(const void *pointer, size_t length)
{
    uintptr_t start = (uintptr_t)pointer;
    if (!length)
        return 1;
    if (!start || length > UINTPTR_MAX - start)
        return 0;
    uintptr_t context = (uintptr_t)&startup.context;
    return start + length <= context ||
           start >= context + sizeof(startup.context);
}
long aether_zsh_vector_read(int fd, const struct iovec *parts, int count)
{
    int saved = errno;
    int64_t result = -EINVAL;
    if (count < 0 || count > 2)
        goto done;
    if (count && !outside_context(parts, (size_t)count * sizeof(*parts))) {
        result = -EFAULT;
        goto done;
    }
    size_t total = 0;
    for (int i = 0; i < count; ++i) {
        if (parts[i].iov_len > (size_t)SSIZE_MAX - total)
            goto done;
        total += parts[i].iov_len;
    }
    for (int i = 0; i < count; ++i)
        if (!outside_context(parts[i].iov_base, parts[i].iov_len)) {
            result = -EFAULT;
            goto done;
        }
    if (!live() || fd < 0 || fd >= 16) {
        result = -EBADF;
        goto done;
    }
    result = 0;
    for (int i = 0; i < count; ++i)
        if (parts[i].iov_len) {
            /* A short first prefix is a valid readv result. One existing
             * context read publishes its confirmed bytes and settles state
             * before unmask/handler reentry; never retry a second component
             * after a partial, EOF, error or uncertain completion. */
            size_t n = parts[i].iov_len < AEFD_READ_MAX ? parts[i].iov_len
                                                        : AEFD_READ_MAX;
            result =
                __aether_io(0, (unsigned long)fd,
                            (unsigned long)(uintptr_t)parts[i].iov_base, n);
            break;
        }
done:
    return libc_result(result, saved);
}
long aether_zsh_read(int fd, void *out, size_t count)
{
    const struct iovec part = {out, count};
    return aether_zsh_vector_read(fd, &part, 1);
}
long aether_zsh_vector_write(int fd, const struct iovec *parts, int count)
{
    int saved = errno;
    long result = -EINVAL;
    if (count < 0 || count > 2)
        goto done;
#if defined(AEFD_ZSH_OPERATOR_NOTE_BINDINGS) || defined(AEFD_PACKAGE_IMPORT)
    if (count && !outside_context(parts, (size_t)count * sizeof(*parts))) {
        result = -EFAULT;
        goto done;
    }
#else
    if (count && !parts)
        goto done;
#endif
    size_t total = 0;
    for (int i = 0; i < count; ++i) {
#if defined(AEFD_ZSH_OPERATOR_NOTE_BINDINGS) || defined(AEFD_PACKAGE_IMPORT)
        if (!outside_context(parts[i].iov_base, parts[i].iov_len)) {
#else
        if (parts[i].iov_len && !parts[i].iov_base) {
#endif
            result = -EFAULT;
            goto done;
        }
        if (parts[i].iov_len > (size_t)SSIZE_MAX - total)
            goto done;
        total += parts[i].iov_len;
    }
#if defined(AEFD_ZSH_OPERATOR_NOTE_BINDINGS) || defined(AEFD_PACKAGE_IMPORT)
    result = live() ? aefd_context_zsh_vector_write(&startup.context, fd, parts,
                                                    count, total)
                    : -EBADF;
#else
    unsigned char bytes[16] = {0};
    size_t limit = total < sizeof(bytes) ? total : sizeof(bytes), used = 0;
    for (int i = 0; i < count && used < limit; ++i) {
        size_t n =
            parts[i].iov_len < limit - used ? parts[i].iov_len : limit - used;
        if (n)
            memcpy(bytes + used, parts[i].iov_base, n);
        used += n;
    }
    result = __aether_io(1, (unsigned long)fd, (unsigned long)(uintptr_t)bytes,
                         limit);
    if (!result && limit)
        result = -EIO;
#endif
done:
    return libc_result(result, saved);
}
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
static size_t path_length(const char *path)
{
    if (!path)
        return 0;
    size_t n = 0;
    while (n < 256) {
        if (!outside_context(path + n, 1))
            return 0;
        if (!path[n])
            return n;
        ++n;
    }
    return n;
}
static int entry_path(const char *path)
{
    return !strcmp(path, "/home/.terminfo/v/vt100") ||
           !strcmp(path, "/home/.terminfo/./v/vt100");
}
static unsigned identity(unsigned index)
{
    int saved = errno;
    if (!live()) {
        errno = EAGAIN;
        return UINT_MAX;
    }
    int64_t result = aefd_native_enter(&startup.context.native);
    if (result) {
        if (result != -EBUSY)
            aefd_client_abort(&startup.context.client);
        (void)libc_result(result, saved);
        return UINT_MAX;
    }
    unsigned value = startup.credentials[index];
    aefd_native_leave(&startup.context.native);
    errno = saved;
    return value;
}
uid_t __wrap_getuid(void) { return (uid_t)identity(0); }
uid_t __wrap_geteuid(void) { return (uid_t)identity(1); }
gid_t __wrap_getgid(void) { return (gid_t)identity(2); }
gid_t __wrap_getegid(void) { return (gid_t)identity(3); }
int __wrap_access(const char *path, int mode)
{
#ifdef AEFD_PACKAGE_HASH
    return aefd_hash_access(path, mode);
#endif
    int saved = errno;
    size_t n = path_length(path);
    int64_t result =
        !path || !n                    ? -EFAULT
        : n == 256                     ? -ENAMETOOLONG
        : !entry_path(path)            ? -ENOENT
        : mode != F_OK && mode != R_OK ? -EOPNOTSUPP
        : !live()
            ? -EBADF
            : aefd_context_access(&startup.context, (const unsigned char *)path,
                                  n, (unsigned)mode);
    return (int)libc_result(result, saved);
}
#ifdef AEFD_ZSH_HOME_CWD_BINDINGS
int __wrap_chdir(const char *path)
{
    int saved = errno;
#ifdef AEFD_ZSH_HELPER_ENTRY
    (void)path;
    return (int)libc_result(-EACCES, saved);
#else
    size_t n = path_length(path);
    int64_t result =
        !path                           ? -EFAULT
        : n == 256                      ? -ENAMETOOLONG
        : !outside_context(path, n + 1) ? -EFAULT
        : !((n == 1 && path[0] == '/') || (n == 5 && !memcmp(path, "/home", 5)))
            ? -EACCES
        : !live() ? -EBADF
                  : aefd_context_home_chdir(&startup.context,
                                            (const unsigned char *)path, n);
    return (int)libc_result(result, saved);
#endif
}
#endif
char *__wrap_getcwd(char *buffer, size_t size)
{
#ifdef AEFD_PACKAGE_HASH
    return aefd_hash_getcwd(buffer, size);
#endif
    int saved = errno;
    if ((buffer && !size) || (size && size < 2)) {
        errno = buffer && !size ? EINVAL : ERANGE;
        return NULL;
    }
    if (!live() || (buffer && !outside_context(buffer, size))) {
        errno = !live() ? EBADF : EFAULT;
        return NULL;
    }
#ifdef AEFD_ZSH_HOME_CWD_BINDINGS
#ifdef AEFD_ZSH_HELPER_ENTRY
    errno = EACCES;
    return NULL;
#endif
    unsigned char path[6];
    int64_t count = aefd_context_home_getcwd(&startup.context, path);
    if (count < 0) {
        (void)libc_result(count, saved);
        return NULL;
    }
    if (size && size < (size_t)count) {
        errno = ERANGE;
        return NULL;
    }
    char *out = buffer ? buffer : malloc(size ? size : (size_t)count);
    if (!out) {
        errno = ENOMEM;
        return NULL;
    }
    memcpy(out, path, (size_t)count);
#else
    char *out = buffer ? buffer : malloc(size ? size : 2);
    if (!out) {
        errno = ENOMEM;
        return NULL;
    }
    int64_t result = aefd_context_root(&startup.context, (unsigned char *)out);
    if (result) {
        if (!buffer)
            free(out);
        (void)libc_result(result, saved);
        return NULL;
    }
#endif
    errno = saved;
    return out;
}
int aether_zsh_directory_probe(const char *path,
                               struct aether_tinfo_directory_view *out)
{
    int saved = errno;
#ifdef AEFD_DEVELOPMENT
    if (!out || !path || strcmp(path, "/home/.terminfo"))
        return (int)libc_result(-ENOENT, saved);
    struct stat value;
    if (stat(path, &value))
        return -1;
    if (!S_ISDIR(value.st_mode) || !value.st_ino)
        return (int)libc_result(-ENOTDIR, saved);
    *out = (struct aether_tinfo_directory_view){
        .kind = 2, .key = value.st_ino, .epoch = startup.identity.epoch};
    errno = saved;
    return 0;
#else
    size_t n = path_length(path);
    int64_t result =
        !out || !outside_context(out, sizeof(*out)) || !path || !n ? -EFAULT
        : n == 256                        ? -ENAMETOOLONG
        : strcmp(path, "/home/.terminfo") ? -ENOENT
        : !live()                         ? -EBADF
                  : aefd_context_directory(&startup.context,
                                           (const unsigned char *)path, n, out);
    return (int)libc_result(result, saved);
#endif
}
#endif
#ifdef AEFD_PACKAGE_HASH
unsigned aefd_shell_hash_role(void) { return live() ? startup.hash_role : 0; }
int __wrap_chdir(const char *path) { return aefd_hash_chdir(path); }
#endif
#if !defined(AEFD_ZSH_HELPER_ENTRY) && !defined(AEFD_FILESYSTEM_RUNNER_BINDINGS)
#if !defined(AEFD_PACKAGE_HASH) || defined(AEFD_DEVELOPMENT)
static int bootstrap(void)
{
    struct sigaction action = {0};
    action.sa_handler = SIG_IGN;
    struct termios saved;
    if (sigaction(SIGINT, &action, NULL) || tcgetattr(0, &saved))
        return -1;
    saved.c_iflag = ICRNL;
    saved.c_oflag = OPOST | ONLCR;
    saved.c_lflag = ISIG | ICANON | ECHO | ECHOE | ECHOK;
    memset(saved.c_cc, 0, NCCS);
    saved.c_cc[VINTR] = 3;
    saved.c_cc[VERASE] = 127;
    saved.c_cc[VKILL] = 21;
    saved.c_cc[VEOF] = 4;
    saved.c_cc[VMIN] = 1;
    return tcsetattr(0, TCSADRAIN, &saved);
}
#endif
#if defined(AEFD_PACKAGE_IMPORT) && !defined(AEFD_DEVELOPMENT)
#include "fd-hash-env.h"
/* This is an entry shape check, not namespace authority. The Rust Owner has
 * already bound committed child arguments to held objects, artifact digests
 * and (for find callbacks) the authenticated enumeration and invocation. */
static int entry_digest(const char *value)
{
    return strlen(value) == 64 && strspn(value, "0123456789abcdef") == 64;
}
static const char *entry_token_path(const char *path, const char *prefix)
{
    size_t n = strlen(prefix);
    if (strncmp(path, prefix, n)) return NULL;
    path += n;
    for (unsigned i = 0; i < 6; ++i)
        if (!path[i] || !((path[i] >= '0' && path[i] <= '9') ||
                          (path[i] >= 'A' && path[i] <= 'Z') ||
                          (path[i] >= 'a' && path[i] <= 'z')))
            return NULL;
    return path + 6;
}
static int entry_candidate(const char *path, const char *tail)
{
    const char *rest = entry_token_path(path, "/pkg/.binary-work.");
    return rest && !strcmp(rest, tail);
}
static int entry_stage(const char *path)
{
    return !strcmp(path, "/pkg/stage/bytecount") ||
           entry_candidate(path, "/candidate/stage/bytecount");
}
static int entry_stage_member(const char *stage, const char *path, int files)
{
    static const char *const members[] = {
        "/usr/local/bin/bytecount", "/usr/local/share/licenses/bytecount/LICENSE",
        "", "/usr", "/usr/local", "/usr/local/bin", "/usr/local/share",
        "/usr/local/share/licenses", "/usr/local/share/licenses/bytecount"
    };
    size_t n = strlen(stage);
    if (strncmp(path, stage, n)) return 0;
    for (unsigned i = 0; i < (files ? 2U : sizeof members / sizeof *members); ++i)
        if (!strcmp(path + n, members[i])) return 1;
    return 0;
}
static int entry_callback(int argc, char **argv, int manifest)
{
    unsigned first = manifest ? 6U : 5U;
    if (argc <= (int)first || !entry_stage(argv[3])) return 0;
    const char *failure = entry_token_path(argv[manifest ? 5 : 4], "/tmp/pkg-mgr-state.");
    if (!failure) return 0;
    if (manifest) {
        const char *rows = entry_token_path(argv[4], "/tmp/pkg-mgr-state.");
        if (!rows || memcmp(argv[4], argv[5], (size_t)(rows - argv[4]))) return 0;
        const char *r = entry_token_path(rows, "/.actual.manifest.tmp.");
        const char *f = entry_token_path(failure, "/.actual.manifest.tmp.");
        if (!r || !f || strcmp(r, ".rows") || strcmp(f, ".failure") ||
            memcmp(rows, failure, (size_t)(r - rows))) return 0;
    } else if (strcmp(failure, "/scan-failure")) return 0;
    for (unsigned i = first; i < (unsigned)argc; ++i) {
        if (!entry_stage_member(argv[3], argv[i], manifest)) return 0;
        for (unsigned j = first; j < i; ++j)
            if (!strcmp(argv[i], argv[j])) return 0;
    }
    return 1;
}
static int import_entry_arguments(int argc, char **argv)
{
    if (argc < 3 || argc > (int)AEFD_TOOL_ARG_COUNT || !argv) return 0;
    for (int i = 0; i < argc; ++i) if (!argv[i]) return 0;
    if (argv[argc] || (strcmp(argv[0], "sh") && strcmp(argv[0], "/pm/bin/sh"))) return 0;
    if (startup.identity.slot == 1) {
        return (argc == 7 && !strcmp(argv[1], "/pm/mk/binary.sh") &&
                !strcmp(argv[2], "native-import") && !strcmp(argv[3], "/pkg") &&
                !strcmp(argv[4], "/bundle") && entry_digest(argv[5]) && entry_digest(argv[6])) ||
               (argc == 4 && !strcmp(argv[1], "/pm/mk/state.sh") &&
                (!strcmp(argv[2], "list") || !strcmp(argv[2], "verify")) && !strcmp(argv[3], "/pkg")) ||
               (argc == 5 && !strcmp(argv[1], "/pm/mk/state.sh") &&
                !strcmp(argv[2], "files") && !strcmp(argv[3], "/pkg") && !strcmp(argv[4], "bytecount")) ||
               (argc == 3 && !strcmp(argv[1], "-c") &&
                !strcmp(argv[2], "/pkg/stage/bytecount/usr/local/bin/bytecount --decimal < /pkg/input > /pkg/output; exit $?"));
    }
    if (startup.identity.slot < 2 || startup.identity.slot > AEFD_PEER_COUNT) return 0;
    if (!strcmp(argv[1], "/pm/mk/check-root.sh"))
        return argc == 3 && !strcmp(argv[2], "state");
    if (!strcmp(argv[1], "/pm/mk/state.sh")) {
        if (!strcmp(argv[2], "_scan")) return entry_callback(argc, argv, 0);
        if (argc == 4 && !strcmp(argv[2], "verify"))
            return !strcmp(argv[3], "/pkg") || entry_candidate(argv[3], "/candidate");
        if (argc == 7 && !strcmp(argv[2], "register") && entry_candidate(argv[3], "/candidate")) {
            const char *tails[] = {"/manifest.tsv", "/build.kv", "/deps"};
            size_t base = strlen(argv[3]) - strlen("/candidate");
            for (unsigned i = 0; i < 3; ++i)
                if (strncmp(argv[3], argv[4 + i], base) || strcmp(argv[4 + i] + base, tails[i])) return 0;
            return 1;
        }
        return 0;
    }
    if (!strcmp(argv[1], "/pm/mk/verify-metadata.sh")) {
        if (!strcmp(argv[2], "_manifest-rows")) return entry_callback(argc, argv, 1);
        /* The existing hash-file entry carries a file already bound by Owner. */
        if (argc == 4 && !strcmp(argv[2], "hash-file")) return 1;
        const char *output = argc == 5 ? entry_token_path(argv[4], "/tmp/pkg-mgr-state.") : NULL;
        return argc == 5 && !strcmp(argv[2], "manifest") && entry_stage(argv[3]) &&
               output && !strcmp(output, "/actual.manifest");
    }
    if (argc == 3 && !strcmp(argv[1], "/pm/mk/file-mode.sh")) {
        const char *member = strstr(argv[2], "/stage/bytecount");
        if (!member) return 0;
        size_t n = (size_t)(member - argv[2]) + strlen("/stage/bytecount");
        if (n >= 128) return 0;
        char stage[128];
        memcpy(stage, argv[2], n); stage[n] = 0;
        return entry_stage(stage) && entry_stage_member(stage, argv[2], 1);
    }
    return 0;
}
#endif
static int64_t ready(void)
{
    if (!live() || startup.context.native.active || startup.context.native.busy)
        return -EINVAL;
    int64_t result = aefd_native_enter(&startup.context.native);
    if (result)
        return result;
    result = startup.context.native.call(startup.context.native.context,
                                         0x20004, 0, 0, 0, 0);
    if (result)
        aefd_client_abort(&startup.context.client);
    aefd_native_leave(&startup.context.native);
    return result;
}
static _Noreturn void failed(void)
{
    if (startup.phase == 2)
        __wrap__exit(143);
    __real__exit(143);
}
int __wrap_main(int argc, char **argv)
{
#ifdef AEFD_RESCUE
    /* Use the committed CRT record directly. No development defaults. */
    extern char **environ;
    if (argc != 5 || !argv || argv[5] || strcmp(argv[0], "sh") ||
        strcmp(argv[1], "-i") || strcmp(argv[2], "+m") ||
        strcmp(argv[3], "+o") || strcmp(argv[4], "zle") ||
        !environ || !environ[0] || strcmp(environ[0], "PS1=AETHER-RESCUE> ") ||
        !environ[1] || strcmp(environ[1], "PATH=/nonexistent") ||
        !environ[2] || strcmp(environ[2], "LC_ALL=C") || environ[3] ||
        aefd_zsh_admit() || !live() || startup.identity.slot != 1 ||
        startup.hash_role != 1 || bootstrap() || ready())
        failed();
    __wrap__exit(__real_main(argc, argv));
#elif defined(AEFD_DEVELOPMENT)
    (void)argc;
    (void)argv;
    if (aefd_zsh_admit() || !live() || !interactive_shell() ||
        startup.hash_role != 1 ||
        setenv("TERM", startup.identity.slot == 1 ? "vt100" : "dumb", 1) ||
        setenv("TERMINFO", "/home/.terminfo", 1) ||
        setenv("HOME", "/home", 1) || setenv("ZDOTDIR", "/dev", 1) ||
        setenv("PS1", "AETHER-ZSH> ", 1) || setenv("PATH", "/pkg", 1) ||
        setenv("LC_ALL", "C", 1) || setenv("ROOT", "/pkg", 1) ||
        setenv("TMPDIR", "/home", 1) || bootstrap() || ready())
        failed();
    char program[] = "zsh", no_global_rcs[] = "-d";
    char interactive[] = "-i", no_monitor[] = "+m";
#ifdef AEFD_DEVELOPMENT_DESKTOP
    if (aefd_graphical_tty(&startup)) {
        /* Avoid a full row of PROMPT_SP padding over the seven-byte PTY. */
        char unset[] = "+o", prompt_sp[] = "PROMPT_SP";
        char *graphical[] = {program, no_global_rcs, interactive, no_monitor,
                             unset, prompt_sp, NULL};
        __wrap__exit(__real_main(6, graphical));
    }
#endif
    char *arguments[] = {program, no_global_rcs, interactive, no_monitor, NULL};
    __wrap__exit(__real_main(4, arguments));
#elif defined(AEFD_PACKAGE_HASH)
    if (argc < 1 || argc > 20 || !argv) failed();
    for (int i = 0; i < argc; ++i) if (!argv[i]) failed();
    if (argv[argc]) failed();
#ifdef AEFD_PACKAGE_QUERY
    if (!argv || !argv[0] || (strcmp(argv[0], "sh") && strcmp(argv[0], "/pm/bin/sh")) ||
        aefd_zsh_admit() || !live() || startup.hash_role != 1)
        failed();
#ifdef AEFD_PACKAGE_IMPORT
    if (!import_entry_arguments(argc, argv)) failed();
#else
    if (startup.identity.slot == 1) {
        if ((argc != 4 && argc != 5) || strcmp(argv[1], "/pm/mk/state.sh") ||
            strcmp(argv[3], "/pkg") ||
            (argc == 4 ? strcmp(argv[2], "list")
                       : strcmp(argv[2], "files") || strcmp(argv[4], "bytecount")))
            failed();
    } else if (!((argc == 3 && !strcmp(argv[1], "/pm/mk/check-root.sh") &&
                  !strcmp(argv[2], "state")) ||
                 (argc == 4 && !strcmp(argv[1], "/pm/mk/verify-metadata.sh") &&
                  !strcmp(argv[2], "hash-file"))))
        failed();
#endif
    if (ready()) failed();
    __wrap__exit(__real_main(argc, argv));
#else
#ifdef AEFD_PACKAGE_MAWK
    if (argc != 2 || !argv || strcmp(argv[0], "sh") ||
        strcmp(argv[1], "/pkg/check.sh") ||
#else
    if (argc != 4 || !argv || strcmp(argv[0], "sh") ||
        strcmp(argv[1], "mk/verify-metadata.sh") ||
        strcmp(argv[2], "hash-file") || strcmp(argv[3], "/pkg/input") ||
#endif
        aefd_zsh_admit() || !live() || startup.identity.slot != 1 ||
        startup.hash_role != 1 || ready())
        failed();
    __wrap__exit(__real_main(argc, argv));
#endif /* package query */
#else
    (void)argc;
    (void)argv;
#ifdef AEFD_ZSH_PROCESS_BINDINGS
    if (aefd_zsh_admit() || !live() ||
#else
    if (entry_fresh != 1)
        failed();
    entry_fresh = 0;
    if (aefd_startup_native(&startup) || !live() ||
#endif
        startup.identity.slot != 1 ||
        startup.identity.epoch != startup.identity.shell_generation ||
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
        setenv("TERMINFO", "/home/.terminfo", 1) ||
        setenv("PS1", "AETHER-ZSH> ", 1) ||
#endif
        bootstrap() || ready())
        failed();
    /* Zsh metafies argv in place, including each ASCII trailing NUL. Keep
     * pointees and vector writable through real main and checked exit. */
    char program[] = "zsh";
#ifdef AEFD_ZSH_LOGIN_STARTUP_BINDINGS
    char no_rcs[] = "-d";
    char interactive[] = "-il";
#else
    char no_rcs[] = "-f";
    char interactive[] = "-i";
#endif
    char no_monitor[] = "+m";
    char *arguments[] = {program, no_rcs, interactive, no_monitor, NULL};
    __wrap__exit(__real_main(4, arguments));
#endif
}
#endif /* Zsh parent entry */
