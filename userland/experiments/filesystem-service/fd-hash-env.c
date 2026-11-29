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
int aefd_hash_arguments(unsigned char out[272], const char *path,
                        char *const argv[], char *const envp[])
{
    if (!out || !path || !argv || !envp || !argv[0] || !argv[1] || argv[2])
        return 0;
    int dirname = !strcmp(path, "/pkg/bin/dirname");
    if ((!dirname && strcmp(path, "/pkg/bin/sha256sum")) ||
        (strcmp(argv[0], dirname ? "dirname" : "sha256sum") &&
         strcmp(argv[0], path)) ||
        strcmp(argv[1], dirname ? "mk/verify-metadata.sh" : "/pkg/input"))
        return 0;
    unsigned char next[272] = {0};
    next[0] = 2;
    next[8] = 4;
    for (unsigned i = 0; i < 2; ++i) {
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
        if ((kind == 0 && strcmp(value, "/pkg/bin")) ||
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
            memcpy(next + 144 + kind * 32, entry, length);
    }
    if (envp[count] || (seen & 15) != 15)
        return 0;
    memcpy(out, next, sizeof next);
    return 1;
}
