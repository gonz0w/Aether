/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-hash-env.h"
#include <assert.h>
#include <string.h>
int main(void)
{
    unsigned char raw[AEFD_TOOL_ARG_BYTES];
    char *env[] = {"PATH=/pkg", "HOME=/home", NULL};
#ifdef AEFD_RESCUE_SET
    char *paths[][6] = {
        {"/bin/awk", "{print $1}", NULL},
        {"/bin/chmod", "600", "/missing", NULL},
        {"/bin/cmp", "/missing", "/absent", NULL},
        {"/bin/cp", "/missing", "/absent", NULL},
        {"/bin/find", "/missing", "-print", NULL},
        {"/bin/grep", "-F", "Aether", NULL},
        {"/bin/ls", "/missing", NULL},
        {"/bin/mv", "/missing", "/absent", NULL},
        {"/bin/rm", "/missing", NULL},
        {"/bin/sed", "s/old/new/g", NULL},
        {"/bin/sha256sum", NULL},
        {"/bin/sort", "--parallel=1", "-S", "64K", NULL},
        {"/bin/stty", "-a", NULL},
        {"/bin/tail", "-n", "2", NULL},
        {"/bin/tr", "-d", "[:space:]", NULL},
        {"/bin/true", NULL},
        {"/bin/false", NULL},
        {"/bin/printf", "TOOL:%s:%d\\n", "ok", "7", NULL},
        {"/bin/echo", "TOOLS", "ok", NULL},
        {"/bin/[", "yes", "=", "yes", "]", NULL},
        {"/bin/pwd", NULL},
        {"/bin/basename", "/a/b", NULL},
        {"/bin/dirname", "/a/b", NULL},
        {"/bin/test", "-e", "/missing", NULL},
        {"/bin/cat", "/missing", NULL},
        {"/bin/head", "/missing", NULL},
        {"/bin/wc", "/missing", NULL},
        {"/bin/mkdir", "/missing", NULL},
        {"/bin/rmdir", "/missing", NULL},
        {"/bin/ln", "/missing", "/new", NULL},
        {"/bin/mktemp", "-q", "/tmp/rXXXXXX", NULL},
    };
    for (unsigned i = 0; i < sizeof paths / sizeof paths[0]; ++i) {
        char **args = paths[i];
        char *path = args[0];
        assert(aefd_hash_arguments(raw, path, args, env));
        assert(!raw[2] && !strcmp((char *)raw + 128, path + 5));
        args[0] = path + 5;
        assert(aefd_hash_arguments(raw, path, args, env));
        assert(!aefd_hash_arguments(raw, "/bin/sh", args, env));
        args[1] = "system(1)";
        assert(!aefd_hash_arguments(raw, path, args, env));
    }
#elif defined(AEFD_RESCUE_TR)
    char *args[] = {"/bin/tr", "-d", "[:space:]", NULL, NULL};
    assert(aefd_hash_arguments(raw, "/bin/tr", args, env));
    assert(raw[0] == 3 && !raw[2] && !memcmp(raw + 128, "tr\0-d\0[:space:]", 16));
    args[0] = "tr";
    assert(aefd_hash_arguments(raw, "/bin/tr", args, env));
    assert(!aefd_hash_arguments(raw, "/bin/echo", args, env));
    assert(!aefd_hash_arguments(raw, "/pkg/tr", args, env));
    args[3] = "extra";
    assert(!aefd_hash_arguments(raw, "/bin/tr", args, env));
    args[3] = NULL;
    args[2] = "a";
    assert(!aefd_hash_arguments(raw, "/bin/tr", args, env));
    args[1] = NULL;
    assert(!aefd_hash_arguments(raw, "/bin/tr", args, env));
#else
    char *args[] = {"/bin/echo", "hi", NULL};
    assert(aefd_hash_arguments(raw, "/bin/echo", args, env));
    assert(raw[0] == 2 && !raw[2] && !memcmp(raw + 128, "echo\0hi", 8));
    assert(!aefd_hash_arguments(raw, "/bin/test", args, env));
    assert(!aefd_hash_arguments(raw, "/pkg/echo", args, env));
    args[0] = "toybox";
    assert(!aefd_hash_arguments(raw, "/bin/toybox", args, env));
    args[0] = "true";
    args[1] = NULL;
    assert(aefd_hash_arguments(raw, "/bin/true", args, env));
#endif
}
