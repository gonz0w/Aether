/* SPDX-License-Identifier: BSD-2-Clause */
#define _POSIX_C_SOURCE 200809L
#include "fd-hash-env.h"
#include <stdint.h>
#include <string.h>
static int cwd(const char *s)
{
    return !strcmp(s, "/") || !strcmp(s, "/pkg") || !strcmp(s, "/pkg/mk") ||
           !strcmp(s, "/pkg/bin");
}
int aefd_hash_arguments(unsigned char out[AEFD_TOOL_ARG_BYTES], const char *path,
                        char *const argv[], char *const envp[])
{
#ifdef AEFD_PACKAGE_MAWK
    static const char *const record[] = {"-v", "mode=record", "-v",
        "expected=bytecount", "-f", "/pkg/state-schema.awk", "/pkg/package.tsv"};
    static const char *const list[] = {"-v", "mode=list", "-v", "query=",
        "-f", "/pkg/state-views.awk", "/pkg/database"};
    if (!out || !path || strcmp(path, "/pkg/awk") || !argv || !envp ||
        !argv[0] || (strcmp(argv[0], "awk") && strcmp(argv[0], path)))
        return 0;
    int is_record = 1, is_list = 1;
    for (unsigned i = 0; i < 7; ++i) {
        if (!argv[i + 1])
            return 0;
        is_record &= !strcmp(argv[i + 1], record[i]);
        is_list &= !strcmp(argv[i + 1], list[i]);
    }
    if (argv[8] || (!is_record && !is_list))
        return 0;
    const unsigned argc = 8;
    const char *search = "/pkg";
#else
    if (!out || !path || !argv || !envp || !argv[0] || !argv[1] || argv[2])
        return 0;
    int dirname = !strcmp(path, "/pkg/bin/dirname");
    if ((!dirname && strcmp(path, "/pkg/bin/sha256sum")) ||
        (strcmp(argv[0], dirname ? "dirname" : "sha256sum") &&
         strcmp(argv[0], path)) ||
        strcmp(argv[1], dirname ? "mk/verify-metadata.sh" : "/pkg/input"))
        return 0;
    const unsigned argc = 2;
    const char *search = "/pkg/bin";
#endif
    unsigned char next[AEFD_TOOL_ARG_BYTES] = {0};
    next[0] = argc;
    next[8] = 4;
    for (unsigned i = 0; i < argc; ++i) {
        size_t n = strnlen(argv[i], 32);
        if (n == 32)
            return 0;
        memcpy(next + 16 + i * 32, argv[i], n);
    }
    unsigned seen = 0, count;
    static const char *const names[] = {
        "PATH=",    "LC_ALL=", "HOME=",   "PWD=",
        "LOGNAME=", "SHLVL=",  "OLDPWD=", "_="};
    for (count = 0; count < 8 && envp[count]; ++count) {
        const char *entry = envp[count];
        size_t length = strnlen(entry, 32);
        if (length == 32)
            return 0;
        unsigned kind;
        for (kind = 0; kind < 8; ++kind)
            if (!strncmp(entry, names[kind], strlen(names[kind])))
                break;
        if (kind == 8 || (seen & (1U << kind)))
            return 0;
        seen |= 1U << kind;
        const char *value = entry + strlen(names[kind]);
        if ((kind == 0 && strcmp(value, search)) ||
            (kind == 1 && strcmp(value, "C")) ||
            (kind == 2 && strcmp(value, "/pkg")) ||
            ((kind == 3 || kind == 6) && !cwd(value)) ||
            (kind == 7 && strcmp(value, path)))
            return 0;
        if (kind == 4)
            for (const unsigned char *p = (const unsigned char *)value; *p; ++p)
                if (*p < 32 || *p > 126)
                    return 0;
        if (kind == 5) {
            if (!*value)
                return 0;
            for (const char *p = value; *p; ++p)
                if (*p < '0' || *p > '9')
                    return 0;
        }
        if (kind < 4)
            memcpy(next + 16 + (AEFD_TOOL_ARG_COUNT + kind) * 32, entry, length);
    }
    if (envp[count] || (seen & 15) != 15)
        return 0;
    memcpy(out, next, sizeof next);
    return 1;
}
