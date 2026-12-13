/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual creation entry bodies with controlled channel/description leaves. */
#define _GNU_SOURCE
#include "fd-startup.h"
#include "fd-table.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/stat.h>
#include <unistd.h>
static struct aefd_startup boot;
static unsigned entered, opened, exchanged, left, selector, encoded, permissions;
static const char *expected_path = "copied";
static int result(int64_t status, int saved)
{
    if (status < 0) { errno = (int)-status; return -1; }
    errno = saved;
    return (int)status;
}
static int64_t enter(struct aefd_startup **out)
{
    ++entered; *out = &boot; return 0;
}
void aefd_native_leave(struct aefd_native *n)
{
    assert(n == &boot.context.native); ++left;
}
int64_t aefd_session_binding(struct aefd_session *session, int fd,
                             struct aefd_binding *binding)
{
    assert(session == &boot.context.session && fd == 7);
    *binding = (struct aefd_binding){AEFD_BIND_FILE, 4, 0, 0};
    return 0;
}
int64_t aefd_table_query_open(struct aefd_bindings *map, struct aefd_client *client,
                              unsigned directory, const unsigned char *path,
                              size_t length, unsigned flags, unsigned mode)
{
    assert(map == &boot.context.map && client == &boot.context.client);
    assert(length == strlen(expected_path) && !memcmp(path, expected_path, length));
    ++opened; selector = directory; encoded = flags; permissions = mode;
    return 5;
}
static int64_t exchange(struct aefd_startup *b, unsigned operation,
                         const uint64_t args[4], const char *path,
                         struct aefd_reply *reply)
{
    (void)reply;
    assert(b == &boot && operation == 19 && !args[3]);
    assert(!strcmp(path, expected_path) && args[1] == strlen(path));
    ++exchanged; selector = (unsigned)args[0]; permissions = (unsigned)args[2];
    return 0;
}
/* The target's musl mode_t is 32 bits. The development host's mode_t is 16;
 * promote only the extracted entry signatures to exercise unknown high bits
 * without truncating them in the test call. This does not test a host ABI. */
#define mode_t uint32_t
#define umask creation_umask
#define mkdirat creation_mkdirat
#include "query-creation-functions.inc"
static void reset(void)
{
    entered = opened = exchanged = left = selector = encoded = permissions = 0;
    errno = ERANGE;
}
static void denied_open(unsigned mode, int flags)
{
    reset();
    assert(aefd_query_openat(7, expected_path, flags, mode) == -1);
    assert(errno == EOPNOTSUPP && !entered && !opened && !exchanged && !left);
}
static void denied_directory(unsigned mode)
{
    reset();
    assert(creation_mkdirat(7, expected_path, mode) == -1);
    assert(errno == EOPNOTSUPP && !entered && !opened && !exchanged && !left);
}
int main(void)
{
    unsigned typed_failures = 0;
    const int cp_flags = O_RDWR | O_CREAT | O_TRUNC;
    const unsigned masks[] = {0077, 0027, 0000, 0200};
    for (unsigned i = 0; i < sizeof masks / sizeof *masks; ++i) {
        creation_umask(masks[i]);
        reset();
        assert(aefd_query_openat(7, expected_path, cp_flags, 0600) == 5);
        assert(entered == 1 && opened == 1 && !exchanged && left == 1);
        assert(selector == 4 && encoded == (3 | 4 | 16));
        assert(permissions == (0600U & ~masks[i]) && errno == ERANGE);
#ifdef AEFD_PACKAGE_IMPORT
        reset();
        int file = aefd_query_openat(7, expected_path, cp_flags, S_IFREG | 0600);
        if (file != 5) {
            fprintf(stderr, "typed cp regular rejected mode=%o errno=%d\n", S_IFREG | 0600, errno);
            assert(file == -1 && errno == EOPNOTSUPP && !entered && !opened && !exchanged && !left);
            ++typed_failures;
        } else {
            assert(entered == 1 && opened == 1 && !exchanged && left == 1);
            assert(selector == 4 && encoded == (3 | 4 | 16));
            assert(permissions == (0600U & ~masks[i]) && errno == ERANGE);
        }
#else
        denied_open(S_IFREG | 0600, cp_flags);
#endif
        reset();
        assert(creation_mkdirat(7, expected_path, 0700) == 0);
        assert(entered == 1 && !opened && exchanged == 1 && left == 1);
        assert(selector == 4 && permissions == (0700U & ~masks[i]) && errno == ERANGE);
#ifdef AEFD_PACKAGE_IMPORT
        reset();
        int directory = creation_mkdirat(7, expected_path, (S_IFDIR | 0700) | 0200);
        if (directory) {
            fprintf(stderr, "typed cp recursive directory rejected mode=%o errno=%d\n", (S_IFDIR | 0700) | 0200, errno);
            assert(directory == -1 && errno == EOPNOTSUPP && !entered && !opened && !exchanged && !left);
            ++typed_failures;
        } else {
            assert(entered == 1 && !opened && exchanged == 1 && left == 1);
            assert(selector == 4 && permissions == (0700U & ~masks[i]) && errno == ERANGE);
        }
#else
        denied_directory(S_IFDIR | 0700);
#endif
    }
    creation_umask(0077);
    reset();
    assert(aefd_query_openat(AT_FDCWD, expected_path, O_RDONLY, 0) == 5);
    assert(selector == 16 && encoded == 1 && permissions == 0);
    const unsigned types[] = {S_IFDIR, S_IFLNK, S_IFCHR, S_IFBLK, S_IFIFO, S_IFSOCK, 0170000};
    for (unsigned i = 0; i < sizeof types / sizeof *types; ++i)
        denied_open(types[i] | 0600, cp_flags);
    const unsigned directory_types[] = {S_IFREG, S_IFLNK, S_IFCHR, S_IFBLK, S_IFIFO, S_IFSOCK, 0170000};
    for (unsigned i = 0; i < sizeof directory_types / sizeof *directory_types; ++i)
        denied_directory(directory_types[i] | 0700);
    const unsigned forbidden[] = {S_ISUID, S_ISGID, S_ISVTX, UINT32_C(1) << 16};
    for (unsigned i = 0; i < sizeof forbidden / sizeof *forbidden; ++i) {
        denied_open(0600 | forbidden[i], cp_flags);
        denied_open(S_IFREG | 0600 | forbidden[i], cp_flags);
        denied_directory(0700 | forbidden[i]);
        denied_directory(S_IFDIR | 0700 | forbidden[i]);
    }
    denied_open(S_IFREG | 0600, O_RDONLY);
    denied_open(S_IFREG | 0600, O_WRONLY | O_TRUNC);
    denied_open(S_IFREG | 0600, cp_flags | O_NONBLOCK);
    assert(!typed_failures);
    puts("QUERY_CREATION_ENTRY_PASS");
}
