/* SPDX-License-Identifier: BSD-2-Clause */
/* The pinned upstream compiler remains one translation unit. Its generated
 * bytes are copied to inherited stdout and are never executed here. */
#define ONE_SOURCE 1
#include "libtcc.c"
#undef text_section
#undef data_section
#undef bss_section
#undef symtab_section
#include "development-cc-format.h"

/* This compiler has no wall-clock grant. TinyCC reaches time() only for its
 * calendar macros. Reject them through its active compilation error boundary
 * before upstream code can consume an unavailable observation. */
time_t time(time_t *out)
{
    (void)out;
    _tcc_error("calendar macros are unsupported");
}

int main(int argc, char **argv)
{
    (void)argv;
    if (argc != 1)
        return 2;
    char source[AETHER_CC_SLOT_BYTES + 1];
    size_t bytes = fread(source, 1, sizeof source, stdin);
    if (ferror(stdin) || !bytes || bytes > AETHER_CC_SLOT_BYTES || memchr(source, 0, bytes))
        return 2;
    source[bytes] = 0;
    TCCState *state = tcc_new();
    if (!state)
        return 2;
    state->nostdinc = 1;
    state->nostdlib = 1;
    int result = 2;
    if (tcc_set_output_type(state, TCC_OUTPUT_OBJ) || tcc_compile_string(state, source))
        goto done;
    Section *text = state->text_section;
    if (!text || !text->data_offset || text->data_offset > AETHER_CC_CODE_BYTES || text->reloc)
        goto done;
    for (int i = 1; i < state->nb_sections; ++i) {
        Section *section = state->sections[i];
        if (section != text && (section->sh_flags & SHF_ALLOC) && section->data_offset)
            goto done;
    }
    int index = find_elf_sym(state->symtab_section, "main");
    if (!index)
        goto done;
    const ElfW(Sym) *main = &((const ElfW(Sym) *)state->symtab_section->data)[index];
    if (ELFW(ST_TYPE)(main->st_info) != STT_FUNC || ELFW(ST_BIND)(main->st_info) != STB_GLOBAL ||
        main->st_shndx != text->sh_num || main->st_value >= text->data_offset || !main->st_size ||
        main->st_size > text->data_offset - main->st_value)
        goto done;
    unsigned char header[AETHER_CC_HEADER_BYTES] = {'A', 'E', 'T', 'C', '0', '0', '0', '1'};
    header[8] = (unsigned char)text->data_offset;
    header[9] = (unsigned char)(text->data_offset >> 8);
    header[10] = (unsigned char)main->st_value;
    header[11] = (unsigned char)(main->st_value >> 8);
    uint32_t sum = aether_cc_checksum(header, text->data, text->data_offset);
    for (unsigned i = 0; i < 4; ++i)
        header[12 + i] = (unsigned char)(sum >> (8 * i));
    if (fwrite(header, 1, sizeof header, stdout) == sizeof header &&
        fwrite(text->data, 1, text->data_offset, stdout) == text->data_offset && !fflush(stdout))
        result = 0;
done:
    tcc_delete(state);
    return result;
}
