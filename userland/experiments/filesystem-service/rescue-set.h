/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AEFD_RESCUE_SET_H
#define AEFD_RESCUE_SET_H
#include <string.h>

#ifdef AEFD_RESCUE_NAMES
static int aefd_rescue_leaf(const char *path)
{
    if (!path || strncmp(path, "/home/", 6)) return 0;
    const char *leaf = path + 6;
    unsigned n = 0;
    for (; leaf[n]; ++n) {
        char c = leaf[n];
        if (n == 16) return 0;
        if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
            (c >= '0' && c <= '9') || c == '_') continue;
        if (!n || (c != '-' && c != '.') || (c == '.' && leaf[n - 1] == '.')) return 0;
    }
    return n != 0;
}
#endif

#ifdef AEFD_RESCUE_BACKUP
static int aefd_rescue_child(const char *path)
{
    if (!path || strncmp(path, "/home/", 6) || strlen(path + 6) > 16) return 0;
    const char *slash = strchr(path + 6, '/');
    if (!slash) return 0;
    char parent[23] = {0}, child[23] = "/home/";
    memcpy(parent, path, slash - path);
    strcpy(child + 6, slash + 1);
    return aefd_rescue_leaf(parent) && aefd_rescue_leaf(child);
}
#endif

/* The shell supplies an explicit path. A fresh helper receives bare argv. */
static int aefd_rescue_set_arguments(const char *path, char *const argv[])
{
#ifdef AEFD_RESCUE_SHELL_TOOLS
    static const char *const allowed[][6] = {
#else
    static const char *const allowed[][5] = {
#endif
        {"awk", "{print $1}", NULL},
        {"chmod", "600", "/missing", NULL},
        {"cmp", "/missing", "/absent", NULL},
#ifdef AEFD_RESCUE_PATHS
        {"cp", "/home/backup", "/home/active", NULL},
#else
        {"cp", "/missing", "/absent", NULL},
#endif
        {"find", "/missing", "-print", NULL},
        {"grep", "-F", "Aether", NULL},
#ifdef AEFD_RESCUE_PATHS
        {"ls", "/home/active", NULL},
#else
        {"ls", "/missing", NULL},
#endif
#ifdef AEFD_RESCUE_PATHS
        {"mv", "/home/active", "/home/moved", NULL},
#else
        {"mv", "/missing", "/absent", NULL},
#endif
#ifdef AEFD_RESCUE_PATHS
        {"rm", "/home/moved", NULL},
#else
        {"rm", "/missing", NULL},
#endif
        {"sed", "s/old/new/g", NULL},
        {"sha256sum", NULL},
        {"sort", "--parallel=1", "-S", "64K", NULL},
        {"stty", "-a", NULL},
        {"tail", "-n", "2", NULL},
        {"tr", "-d", "[:space:]", NULL},
#ifdef AEFD_RESCUE_SHELL_TOOLS
        {"true", NULL},
        {"false", NULL},
        {"printf", "TOOL:%s:%d\\n", "ok", "7", NULL},
        {"echo", "TOOLS", "ok", NULL},
        {"[", "yes", "=", "yes", "]", NULL},
        {"pwd", NULL},
        {"basename", "/a/b", NULL},
        {"dirname", "/a/b", NULL},
        {"test", "-e", "/missing", NULL},
#ifdef AEFD_RESCUE_PATHS
        {"cat", "/home/active", NULL},
#else
        {"cat", "/missing", NULL},
#endif
        {"head", "/missing", NULL},
        {"wc", "/missing", NULL},
        {"mkdir", "/missing", NULL},
        {"rmdir", "/missing", NULL},
        {"ln", "/missing", "/new", NULL},
        {"mktemp", "-q", "/tmp/rXXXXXX", NULL},
#endif
    };
    if (!argv || !argv[0]) return 0;
    const char *name = argv[0];
    if (path) {
        if (strncmp(path, "/bin/", 5)) return 0;
        name = path + 5;
        if (strcmp(argv[0], name) && strcmp(argv[0], path)) return 0;
    }
#ifdef AEFD_RESCUE_BACKUP
    if ((!strcmp(name, "cp") || !strcmp(name, "cmp")) &&
        (aefd_rescue_child(argv[1]) || (argv[1] && aefd_rescue_child(argv[2]))))
        return argv[1] && argv[2] && !argv[3] && strcmp(argv[1], argv[2]) &&
            ((aefd_rescue_leaf(argv[1]) && (aefd_rescue_leaf(argv[2]) || aefd_rescue_child(argv[2]))) ||
             (aefd_rescue_child(argv[1]) && aefd_rescue_leaf(argv[2])));
    if ((!strcmp(name, "rm") || !strcmp(name, "sha256sum")
#ifdef AEFD_RESCUE_SHELL_TOOLS
         || !strcmp(name, "cat")
#endif
        ) && aefd_rescue_child(argv[1])) return !argv[2];
#endif
#ifdef AEFD_RESCUE_MOVE
    if (!strcmp(name, "mv") && aefd_rescue_child(argv[1]))
        return aefd_rescue_child(argv[2]) && strcmp(argv[1], argv[2]) && !argv[3];
#endif
#ifdef AEFD_RESCUE_SELECT
    if (!strcmp(name, "ls") && argv[1] && !strcmp(argv[1], "-1"))
        return aefd_rescue_leaf(argv[2]) && !argv[3];
#endif
#ifdef AEFD_RESCUE_DIRS
    if (!strcmp(name, "ls") && argv[1] && !strcmp(argv[1], "-d"))
        return aefd_rescue_leaf(argv[2]) && !argv[3];
    if (!strcmp(name, "chmod") && argv[1] &&
        (!strcmp(argv[1], "700") || !strcmp(argv[1], "755")))
        return aefd_rescue_leaf(argv[2]) && !argv[3];
    if (!strcmp(name, "find") && aefd_rescue_leaf(argv[1]))
        return argv[2] && !strcmp(argv[2], "-maxdepth") &&
               argv[3] && !strcmp(argv[3], "0") &&
               argv[4] && !strcmp(argv[4], "-type") &&
               argv[5] && !strcmp(argv[5], "d") &&
               argv[6] && !strcmp(argv[6], "-perm") && argv[7] &&
               (!strcmp(argv[7], "0700") || !strcmp(argv[7], "0755")) && !argv[8];
#ifdef AEFD_RESCUE_SHELL_TOOLS
    if ((!strcmp(name, "mkdir") || !strcmp(name, "rmdir")) && aefd_rescue_leaf(argv[1]))
        return !argv[2];
#endif
#endif
#ifdef AEFD_RESCUE_NAMES
    if (!strcmp(name, "cp") || !strcmp(name, "mv"))
        return aefd_rescue_leaf(argv[1]) && aefd_rescue_leaf(argv[2]) &&
               strcmp(argv[1], argv[2]) && !argv[3];
    if (!strcmp(name, "ls") || !strcmp(name, "rm")
#ifdef AEFD_RESCUE_SHELL_TOOLS
        || !strcmp(name, "cat")
#endif
    )
        return aefd_rescue_leaf(argv[1]) && !argv[2];
#endif
#ifdef AEFD_RESCUE_INSPECT
    if (!strcmp(name, "cmp") && aefd_rescue_leaf(argv[1]))
        return aefd_rescue_leaf(argv[2]) && strcmp(argv[1], argv[2]) && !argv[3];
#endif
#if defined(AEFD_RESCUE_TRANSFORM) && defined(AEFD_RESCUE_SHELL_TOOLS)
    if (!strcmp(name, "head") && argv[1] && !strcmp(argv[1], "-n"))
        return argv[2] && !strcmp(argv[2], "2") && aefd_rescue_leaf(argv[3]) && !argv[4];
    if (!strcmp(name, "wc") && argv[1] && !strcmp(argv[1], "-l"))
        return aefd_rescue_leaf(argv[2]) && !argv[3];
#endif
    for (unsigned i = 0; i < sizeof allowed / sizeof allowed[0]; ++i) {
        if (strcmp(name, allowed[i][0])) continue;
        unsigned j = 1;
        while (allowed[i][j]) {
            if (!argv[j] || strcmp(argv[j], allowed[i][j])) return 0;
            ++j;
        }
#ifdef AEFD_RESCUE_INSPECT
        if (argv[j] && (
#ifdef AEFD_RESCUE_TRANSFORM
                        !strcmp(name, "awk") || !strcmp(name, "sort") ||
#endif
                        !strcmp(name, "grep") || !strcmp(name, "sed") ||
                        !strcmp(name, "tail") || !strcmp(name, "sha256sum")))
            return aefd_rescue_leaf(argv[j]) && !argv[j + 1];
#endif
        return !argv[j];
    }
    return 0;
}
#endif
