/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DEVELOPMENT_CC_ARGUMENTS_H
#define AETHER_DEVELOPMENT_CC_ARGUMENTS_H
#include <string.h>

/* Used by both process callers and the compiler. FILE independently derives
 * the read set and single write grant from the committed launch record. */
struct aecc_command {
    unsigned first, count;
    int compile, archive, binary;
    const char *output;
};

static int aecc_flat(const char *name, size_t size)
{
    return size && size <= 63 && name[0] != '-' && name[0] != '.' &&
           !strstr(name, "..") &&
           strspn(name, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") == size;
}

/* A path is relative to the held home directory. Keep the complete spelling
 * for file grants, but archive members and output policy use its basename. */
static const char *aecc_leaf(const char *path, size_t size)
{
    if (!size || size > 63) return NULL;
    const char *slash = strchr(path, '/');
    if (!slash) return aecc_flat(path, size) ? path : NULL;
    size_t prefix = (size_t)(slash - path);
    if (!aecc_flat(path, prefix) || !aecc_flat(slash + 1, size - prefix - 1)) return NULL;
    return slash + 1;
}

static int aecc_parse(char *const argv[], struct aecc_command *cmd)
{
    *cmd = (struct aecc_command){.first = 1};
    if (!argv[1]) return 1; /* inherited source and output */
    cmd->compile = !strcmp(argv[1], "-c");
    cmd->archive = !strcmp(argv[1], "-ar");
    if (cmd->compile || cmd->archive) ++cmd->first;
    unsigned end = cmd->first;
    while (argv[end]) {
        if (end >= 10) return 0;
        ++end;
    }
    if (end >= cmd->first + 2 && !strcmp(argv[end - 2], "-o")) {
        const char *name = argv[end - 1];
        size_t n = strnlen(name, 64);
        const char *leaf = aecc_leaf(name, n);
        if (!leaf) return 0;
        if (cmd->compile || cmd->archive) {
            if (n < 3 || strcmp(name + n - 2, cmd->compile ? ".o" : ".a")) return 0;
        } else if (strchr(leaf, '.') || !strcmp(leaf, "Makefile")) return 0;
        cmd->output = name;
        end -= 2;
    }
    cmd->count = end - cmd->first;
    if (!cmd->count || cmd->count > 8) return 0;
    unsigned sources = 0, objects = 0, archives = 0;
    for (unsigned i = cmd->first; i < end; ++i) {
        const char *name = argv[i];
        size_t n = strnlen(name, 64);
        const char *leaf = aecc_leaf(name, n);
        if (n < 3 || !leaf || name[n - 2] != '.' ||
            (cmd->archive && strlen(leaf) > 15)) return 0;
        for (unsigned j = cmd->first; j < i; ++j)
            if (!strcmp(name, argv[j])) return 0;
        switch (name[n - 1]) {
        case 'c': ++sources; break;
        case 'h': break;
        case 'o': ++objects; break;
        case 'a': ++archives; break;
        default: return 0;
        }
    }
    cmd->binary = objects || archives;
    if (cmd->archive) return objects == cmd->count;
    if (cmd->binary) return !cmd->compile && objects && objects + archives == cmd->count;
    return cmd->compile ? sources == 1 : sources > 0;
}
#endif
