/* SPDX-License-Identifier: BSD-2-Clause */
/* The pinned upstream compiler remains one translation unit. Its generated
 * bytes are published only after validation and never executed here. */
#define ONE_SOURCE 1
#include "tcc.h"
#include "development-cc-headers.h"
#define open aether_cc_include_open
#define read aether_cc_include_read
#define close aether_cc_include_close
#include "libtcc.c"
#undef open
#undef read
#undef close
#undef malloc
#undef free
#undef text_section
#undef data_section
#undef bss_section
#undef symtab_section
#include "development-cc-format.h"
#include "development-cc-link.h"
#include "development-cc-archive.h"

/* This compiler has no wall-clock grant. TinyCC reaches time() only for its
 * calendar macros. Reject them through its active compilation error boundary
 * before upstream code can consume an unavailable observation. */
time_t time(time_t *out)
{
    (void)out;
    _tcc_error("calendar macros are unsupported");
}

static int aether_cc_load(const struct aecc_command *cmd, char **argv)
{
    for (unsigned i = cmd->first; i < cmd->first + cmd->count; ++i) {
        size_t size = strlen(argv[i]);
        for (unsigned j = 0; j < sizeof aether_cc_headers / sizeof *aether_cc_headers; ++j)
            if (!strcmp(aecc_leaf(argv[i], size), aether_cc_headers[j].name)) return 0;
        struct aether_cc_source *source = &aether_cc_sources[aether_cc_source_count];
        memcpy(source->name, argv[i], size + 1);
        char *bytes = malloc(AETHER_CC_SLOT_BYTES + 1);
        if (!bytes) return 0;
        source->bytes = bytes;
        ++aether_cc_source_count;
        int fd = open(argv[i], O_RDONLY);
        if (fd < 0) return 0;
        size_t used = 0;
        int valid = 1;
        while (used <= AETHER_CC_SLOT_BYTES) {
            ssize_t n = read(fd, bytes + used, AETHER_CC_SLOT_BYTES + 1 - used);
            if (n < 0) { valid = 0; break; }
            if (!n) break;
            if ((size_t)n > AETHER_CC_SLOT_BYTES + 1 - used) { valid = 0; break; }
            used += (size_t)n;
        }
        if (close(fd) || !valid || used > AETHER_CC_SLOT_BYTES || !used || (!cmd->binary && memchr(bytes, 0, used))) return 0;
        bytes[used] = 0;
        source->size = used;
    }
    return 1;
}

int main(int argc, char **argv)
{
    char *source = NULL;
    struct aecc_command cmd;
    if (!aecc_parse(argv, &cmd)) return 2;
    aecc_output = cmd.output;
    int result = 2;
    TCCState *state = NULL;
    if (argc == 1) {
        source = malloc(AETHER_CC_SLOT_BYTES + 1);
        if (!source) goto done;
        size_t bytes = fread(source, 1, AETHER_CC_SLOT_BYTES + 1, stdin);
        if (ferror(stdin) || !bytes || bytes > AETHER_CC_SLOT_BYTES || memchr(source, 0, bytes)) goto done;
        source[bytes] = 0;
    } else if (!aether_cc_load(&cmd, argv)) {
        goto done;
    }
    if (cmd.binary) {
        const char *names[AETHER_CC_SOURCES];
        const unsigned char *bytes[AETHER_CC_SOURCES];
        size_t sizes[AETHER_CC_SOURCES];
        for (unsigned i = 0; i < aether_cc_source_count; ++i) {
            const char *path = aether_cc_sources[i].name;
            names[i] = cmd.archive ? aecc_leaf(path, strlen(path)) : path;
            bytes[i] = (const unsigned char *)aether_cc_sources[i].bytes;
            sizes[i] = aether_cc_sources[i].size;
        }
        result = cmd.archive ? aecc_archive(names, bytes, sizes, cmd.count)
                             : aecc_link_inputs(names, bytes, sizes, cmd.count);
        goto done;
    }
    state = tcc_new();
    if (!state)
        goto done;
    state->nostdinc = 1;
    state->nostdlib = 1;
    if (tcc_set_output_type(state, TCC_OUTPUT_OBJ) || tcc_add_sysinclude_path(state, "/aether/include")) goto done;
    if (argc == 1) {
        if (tcc_compile_string(state, source)) goto done;
    } else {
        for (unsigned i = 0; i < aether_cc_source_count; ++i) {
            const struct aether_cc_source *unit = &aether_cc_sources[i];
            if (unit->name[strlen(unit->name) - 1] == 'c') {
                if (tcc_compile_string(state, unit->bytes)) goto done;
            }
        }
    }
    result = cmd.compile ? aether_cc_object(state) : aether_cc_link(state);
done:
    free(source);
    if (state) tcc_delete(state);
    for (unsigned i = 0; i < aether_cc_source_count; ++i) free((void *)aether_cc_sources[i].bytes);
    return result;
}
