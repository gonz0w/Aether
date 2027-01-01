/* SPDX-License-Identifier: BSD-2-Clause */
#define _POSIX_C_SOURCE 200809L
#include "fd-hash-env.h"
#include <stdint.h>
#include <string.h>
#ifdef AEFD_PACKAGE_QUERY
static unsigned short word16(const unsigned char *raw, unsigned at)
{
    return (unsigned short)(raw[at] | (unsigned)raw[at + 1] << 8);
}
static void put16(unsigned char *raw, unsigned at, unsigned value)
{
    raw[at] = (unsigned char)value;
    raw[at + 1] = (unsigned char)(value >> 8);
}
int aefd_query_arguments_valid(const unsigned char raw[AEFD_TOOL_ARG_BYTES])
{
    if (!raw) return 0;
    unsigned argc = word16(raw, 0), envc = word16(raw, 2), used = word16(raw, 4);
    if (!argc || argc > AEFD_TOOL_ARG_COUNT || envc > AEFD_TOOL_ENV_COUNT || used > AEFD_TOOL_STRING_BYTES || word16(raw, 6) != 1)
        return 0;
    for (unsigned i = 8; i < 16; ++i) if (raw[i]) return 0;
    for (unsigned i = 56 + AEFD_TOOL_ENV_COUNT * 2; i < 128; ++i) if (raw[i]) return 0;
    unsigned at = 0;
    for (unsigned which = 0; which < 2; ++which) {
        unsigned count = which ? envc : argc, slots = which ? AEFD_TOOL_ENV_COUNT : AEFD_TOOL_ARG_COUNT;
        unsigned offsets = which ? 56 : 16, bound = which ? AEFD_TOOL_ENV_BYTES : 160;
        for (unsigned i = 0; i < slots; ++i) {
            unsigned offset = word16(raw, offsets + i * 2);
            if (i >= count) { if (offset) return 0; continue; }
            if (offset != at || at >= used) return 0;
            unsigned start = at;
            while (at < used && raw[128 + at]) ++at;
            if (at == used || at - start + 1 > bound || (!which && !i && at == start))
                return 0;
            ++at;
        }
    }
    if (at != used) return 0;
    for (; at < AEFD_TOOL_STRING_BYTES; ++at) if (raw[128 + at]) return 0;
    return 1;
}
#ifdef AEFD_DEVELOPMENT_CC
#include "development-cc-arguments.h"
static int cc_arguments(const char *path, char *const argv[], int compiler)
{
    if (strcmp(argv[0], path)) return 0;
    if (compiler) {
        struct aecc_command cmd;
        return aecc_parse(argv, &cmd);
    }
    struct aecc_run cmd;
    return aecc_run_parse(argv, &cmd);
}
#endif
#if defined(AEFD_RESCUE_SHELL_TOOLS) && defined(AEFD_RESCUE_SET)
#include "rescue-set.h"
#elif defined(AEFD_RESCUE_SHELL_TOOLS) && !defined(AEFD_RESCUE_TR)
#include "../package-hash-fit/rescue-names.h"
#endif
static int query_path(const char *path, char *const argv[])
{
#if defined(AEFD_RESCUE_SHELL_TOOLS) && defined(AEFD_RESCUE_SET)
    return aefd_rescue_set_arguments(path, argv);
#elif defined(AEFD_RESCUE_SHELL_TOOLS) && defined(AEFD_RESCUE_TR)
    return !strcmp(path, "/bin/tr") &&
           (!strcmp(argv[0], path) || !strcmp(argv[0], "tr")) &&
           argv[1] && !strcmp(argv[1], "-d") &&
           argv[2] && !strcmp(argv[2], "[:space:]") && !argv[3];
#elif defined(AEFD_RESCUE_SHELL_TOOLS)
    return !strncmp(path, "/bin/", 5) && aefd_rescue_name(path + 5) &&
           (!strcmp(argv[0], path) || !strcmp(argv[0], path + 5));
#elif defined(AEFD_DEVELOPMENT)
#ifdef AEFD_DEVELOPMENT_CC
    if (!strcmp(path, "/bin/cc"))
        return cc_arguments(path, argv, 1);
#ifndef AEFD_MAKE_RECIPES
    if (!strcmp(path, "/bin/run"))
        return cc_arguments(path, argv, 0);
#endif
    if (!strcmp(path, "/pkg/cut") || !strcmp(path, "/pkg/grep"))
        return 0;
#endif
    if (!argv[1]) return 0;
#ifdef AEFD_DEVELOPMENT_MAKE
    if (!strcmp(path, "/pkg/make")) {
        if (strcmp(argv[0], path) && strcmp(argv[0], "make")) return 0;
        if (!strcmp(argv[1], "--version")) return !argv[2];
        if (strcmp(argv[1], "-f/home/Makefile")) return 0;
        if (!argv[2]) return 1;
        if (argv[3] || !*argv[2] || argv[2][0] == '-') return 0;
        size_t n = strnlen(argv[2], 65);
#ifdef AEFD_DEVELOPMENT_CC
        const char *leaf = aecc_leaf(argv[2], n);
        if (leaf && (!strchr(leaf, '.') || (n >= 3 &&
            (!strcmp(argv[2] + n - 2, ".o") || !strcmp(argv[2] + n - 2, ".a"))))) return 1;
#endif
        return n <= 64 && strspn(argv[2], "abcdefghijklmnopqrstuvwxyz"
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") == n;
    }
#endif
    if (argv[2]) return 0;
    return (!strcmp(path, "/pkg/bytecount") &&
            (!strcmp(argv[0], path) || !strcmp(argv[0], "bytecount")) &&
            !strcmp(argv[1], "--decimal")) ||
           (!strcmp(path, "/pkg/wc") &&
            (!strcmp(argv[0], path) || !strcmp(argv[0], "wc")) &&
            !strcmp(argv[1], "-l")) ||
           (!strcmp(path, "/pkg/cut") &&
            (!strcmp(argv[0], path) || !strcmp(argv[0], "cut")) &&
            !strcmp(argv[1], "-f3")) ||
           (!strcmp(path, "/pkg/grep") &&
            (!strcmp(argv[0], path) || !strcmp(argv[0], "grep")) &&
            !strcmp(argv[1], "GENERATE_STDIO_H_FALSE\"]=\"\""));
#else
    static const char *const tools[] = {
        "awk", "cat", "dirname", "find", "id", "ls", "mktemp", "rm", "sha256sum", "sort"
#ifdef AEFD_PACKAGE_IMPORT
        , "basename", "chmod", "cmp", "cp", "mkdir", "mv", "sed", "stat", "tr", "wc"
#endif
    };
    const char *name = NULL;
#ifdef AEFD_PACKAGE_IMPORT
    static const char installed[] = "/pkg/stage/bytecount/usr/local/bin/bytecount";
    if (!strcmp(path, installed))
        return !strcmp(argv[0], path) && argv[1] &&
               !strcmp(argv[1], "--decimal") && !argv[2];
#endif
    if (strncmp(path, "/pm/bin/", 8)) return 0;
    for (unsigned i = 0; i < sizeof tools / sizeof *tools; ++i)
        if (!strcmp(path + 8, tools[i])) name = tools[i];
    if (!name && !strcmp(path + 8, "sh")) {
        name = "sh";
        if (!argv[1]) return 0;
#ifdef AEFD_PACKAGE_IMPORT
        // This frame carries a request. The Rust Owner checks exact operation,
        // invocation provenance, held paths and arguments before publication.
        if (!strcmp(argv[1], "/pm/mk/state.sh") ||
            !strcmp(argv[1], "/pm/mk/binary.sh") ||
            !strcmp(argv[1], "/pm/mk/file-mode.sh") ||
            !strcmp(argv[1], "/pm/mk/check-root.sh") ||
            !strcmp(argv[1], "/pm/mk/verify-metadata.sh"))
            return !strcmp(argv[0], name) || !strcmp(argv[0], path);
        return 0;
#else
        if (!strcmp(argv[1], "/pm/mk/check-root.sh")) {
            if (!argv[2] || strcmp(argv[2], "state") || argv[3]) return 0;
        } else if (!strcmp(argv[1], "/pm/mk/verify-metadata.sh")) {
            if (!argv[2] || strcmp(argv[2], "hash-file") || !argv[3] || argv[4]) return 0;
        } else return 0;
#endif
    }
    return name && (!strcmp(argv[0], name) || !strcmp(argv[0], path));
#endif
}
int aefd_hash_arguments(unsigned char out[AEFD_TOOL_ARG_BYTES], const char *path,
                        char *const argv[], char *const envp[])
{
    if (!out || !path || !argv || !argv[0] || !envp || !query_path(path, argv))
        return 0;
    unsigned char next[AEFD_TOOL_ARG_BYTES] = {0};
    unsigned used = 0, argc = 0, envc = 0, seen = 0;
    while (argc < AEFD_TOOL_ARG_COUNT && argv[argc]) {
        const char *value = argv[argc];
#ifdef AEFD_RESCUE_SHELL_TOOLS
        if (!argc) value = path + 5;
#endif
        size_t length = strnlen(value, 160);
        if (length == 160 || used + length + 1 > AEFD_TOOL_STRING_BYTES) return 0;
        put16(next, 16 + argc * 2, used);
        memcpy(next + 128 + used, value, length);
        used += (unsigned)length + 1;
        ++argc;
    }
    if (argv[argc]) return 0;
#ifdef AEFD_RESCUE_SHELL_TOOLS
    /* No environment is inherited by a rescue tool. */
    (void)seen;
#else
    static const char *const names[] = {
        "PATH=", "LC_ALL=", "HOME=", "PWD=", "ROOT=", "TMPDIR=",
        "SHLVL=", "OLDPWD=", "_=", "LOGNAME="
#ifdef AEFD_PACKAGE_IMPORT
        , "KEY=", "DIGEST="
#endif
    };
#ifdef AEFD_DEVELOPMENT
    /* Keep the actual six service-scoped values. Interactive TERM/PS1 and
     * Zsh's own exported bookkeeping confer no executable authority. */
    char *filtered[7] = {0};
    unsigned count = 0;
    for (unsigned i = 0; envp[i]; ++i) {
        if (i == 64) return 0;
#ifdef AEFD_DEVELOPMENT_MAKE
        if (!strcmp(path, "/pkg/make") &&
            (!strncmp(envp[i], "MAKEFLAGS=", 10) ||
             !strncmp(envp[i], "MAKEFILES=", 10) ||
             !strncmp(envp[i], "GNUMAKEFLAGS=", 13))) return 0;
#endif
        for (unsigned kind = 0; kind < 6; ++kind)
            if (!strncmp(envp[i], names[kind], strlen(names[kind]))) {
                if (count == 6) return 0;
                filtered[count++] = envp[i];
            }
    }
    envp = filtered;
#endif
    while (envc < AEFD_TOOL_ENV_COUNT && envp[envc]) {
        const char *entry = envp[envc];
        size_t length = strnlen(entry, AEFD_TOOL_ENV_BYTES);
        if (length == AEFD_TOOL_ENV_BYTES || used + length + 1 > AEFD_TOOL_STRING_BYTES) return 0;
        unsigned kind;
        for (kind = 0; kind < AEFD_TOOL_ENV_COUNT; ++kind)
            if (!strncmp(entry, names[kind], strlen(names[kind]))) break;
        if (kind == AEFD_TOOL_ENV_COUNT || (seen & (1U << kind))) return 0;
        const char *value = entry + strlen(names[kind]);
#ifdef AEFD_DEVELOPMENT
        if ((kind == 0 && strcmp(value, "/pkg")) ||
            (kind == 1 && strcmp(value, "C")) ||
            (kind == 2 && strcmp(value, "/home")) ||
            (kind == 3 && strcmp(value, "/home")) ||
            (kind == 4 && strcmp(value, "/pkg")) ||
            (kind == 5 && strcmp(value, "/home")))
            return 0;
#else
        if ((kind == 0 && strcmp(value, "/pm/bin")) ||
            (kind == 1 && strcmp(value, "C")) ||
            (kind == 2 && strcmp(value, "/pm")) ||
#ifndef AEFD_PACKAGE_IMPORT
            (kind == 3 && strcmp(value, "/pm") && strcmp(value, "/pm/mk") && strcmp(value, "/pkg")) ||
            (kind == 4 && strcmp(value, "/pkg")) ||
#endif
            (kind == 5 && strcmp(value, "/tmp"))
#ifndef AEFD_PACKAGE_IMPORT
            ||
            (kind == 7 && strcmp(value, "/pm") && strcmp(value, "/pm/mk") && strcmp(value, "/pkg"))
#endif
            )
            return 0;
#endif
#ifdef AEFD_PACKAGE_IMPORT
        if ((kind == 3 || kind == 4 || kind == 7) && value[0] != '/')
            return 0;
        if (kind == 10 && !*value)
            return 0;
        if (kind == 11 &&
            (strlen(value) != 64 || strspn(value, "0123456789abcdef") != 64))
            return 0;
#endif
        if (kind == 6) {
            if (!*value) return 0;
            for (const char *p = value; *p; ++p) if (*p < '0' || *p > '9') return 0;
        }
        for (const unsigned char *p = (const unsigned char *)entry; *p; ++p)
            if (*p < 32 || *p > 126) return 0;
        seen |= 1U << kind;
        put16(next, 56 + envc * 2, used);
        memcpy(next + 128 + used, entry, length);
        used += (unsigned)length + 1;
        ++envc;
    }
    if (envp[envc] || (seen & 63) != 63) return 0;
#endif
    put16(next, 0, argc);
    put16(next, 2, envc);
    put16(next, 4, used);
    put16(next, 6, 1);
    if (!aefd_query_arguments_valid(next)) return 0;
    memcpy(out, next, sizeof next);
    return 1;
}
#else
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

#endif
