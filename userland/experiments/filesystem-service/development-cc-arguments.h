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

/* Grant lists are validated before the committed launch is sent. FILE remains
 * the authority for resolving names and deriving the corresponding grants. */
struct aecc_run { unsigned program; };

static int aecc_run_list(const char *list, unsigned limit, char names[5][64], unsigned *count)
{
    unsigned entries = 0;
    for (;;) {
        const char *comma = strchr(list, ',');
        size_t size = comma ? (size_t)(comma - list) : strlen(list);
        if (!size || size > 63 || entries == limit) return 0;
        char name[64];
        memcpy(name, list, size);
        name[size] = 0;
        if (!aecc_leaf(name, size)) return 0;
        for (unsigned i = 0; i < *count; ++i)
            if (!strcmp(name, names[i])) return 0;
        memcpy(names[(*count)++], name, size + 1);
        ++entries;
        if (!comma) return 1;
        list = comma + 1;
    }
}

static inline int aecc_run_parse(char *const argv[], struct aecc_run *cmd)
{
    *cmd = (struct aecc_run){.program = 1};
    unsigned argc = 0;
    while (argv[argc]) {
        if (argc == 9) return 0;
        /* Only plain home programs accept empty argument data. */
        if (!argv[argc][0] && (argc < 2 || !aecc_flat(argv[1], strnlen(argv[1], 64))))
            return 0;
        ++argc;
    }
    if (argc == 1) return 1; /* inherited executable and streams */
    char names[5][64];
    unsigned count = 0;
    if (!strcmp(argv[1], "--read")) {
        if (argc < 4 || !aecc_leaf(argv[2], strnlen(argv[2], 64))) return 0;
        cmd->program = 3;
    } else {
        if (!strncmp(argv[cmd->program], "--read=", 7)) {
            if (!aecc_run_list(argv[cmd->program] + 7, 2, names, &count)) return 0;
            if (++cmd->program == argc) return 0;
        }
        if (!strncmp(argv[cmd->program], "--create=", 9)) {
            if (!aecc_run_list(argv[cmd->program] + 9, 3, names, &count)) return 0;
            if (++cmd->program == argc) return 0;
        }
    }
    const char *program = argv[cmd->program];
    if (program[0] == '@') {
        const char *local = program + 1;
        size_t length = strnlen(local, 25);
        if (!length || length > 24 || *local < 'a' || *local > 'z' ||
            strspn(local, "abcdefghijklmnopqrstuvwxyz0123456789-") != length) return 0;
    } else if (!aecc_leaf(program, strnlen(program, 64))) return 0;
    return 1; /* Program arguments are never interpreted as grant options. */
}

static inline int aecc_parse(char *const argv[], struct aecc_command *cmd)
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
