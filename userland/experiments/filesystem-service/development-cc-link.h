/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DEVELOPMENT_CC_LINK_H
#define AETHER_DEVELOPMENT_CC_LINK_H

/* Included after the pinned libtcc translation unit and format helpers. The
 * compiler's sections are data here. No generated instruction is executed. */
static const char *aether_cc_symbol_name(Section *table, const ElfW(Sym) *symbol)
{
    if (!table->link || symbol->st_name >= table->link->data_offset)
        return NULL;
    const char *name = (const char *)table->link->data + symbol->st_name;
    if (!memchr(name, 0, table->link->data_offset - symbol->st_name))
        return NULL;
    return name;
}

static int aether_cc_literal(const ElfW(Sym) *symbol, const char *name,
                              const Section *data)
{
    /* TinyCC names its anonymous string literals L.<decimal>. Named objects
     * retain storage semantics and cannot be placed in the immutable slot. */
    if (symbol->st_shndx != data->sh_num ||
        ELFW(ST_BIND)(symbol->st_info) != STB_LOCAL ||
        ELFW(ST_TYPE)(symbol->st_info) != STT_OBJECT ||
        strncmp(name, "L.", 2) || !name[2])
        return 0;
    for (size_t i = 2; name[i]; ++i)
        if (name[i] < '0' || name[i] > '9')
            return 0;
    return symbol->st_size && symbol->st_value <= data->data_offset &&
           symbol->st_size <= data->data_offset - symbol->st_value;
}

static int aether_cc_export(const char *name, uint32_t *address)
{
#define X(index, symbol) \
    if (!strcmp(name, #symbol)) { \
        *address = AETHER_CC_SLOT_BYTES + 8U * (index); \
        return 1; \
    }
#include "development-cc-exports.def"
#undef X
    return 0;
}

static int aether_cc_link(TCCState *state)
{
    Section *text = state->text_section, *data = state->data_section;
    Section *table = state->symtab_section;
    if (!text || !data || !table || !text->data_offset ||
        text->data_offset > AETHER_CC_CODE_BYTES ||
        table->data_offset % sizeof(ElfW(Sym)) || !table->data || !text->data ||
        !table->link || !table->link->data ||
        data->reloc || state->bss_section->data_offset)
        return 2;
    size_t literal_at = (text->data_offset + 15U) & ~(size_t)15U;
    if (!data->data_offset)
        literal_at = text->data_offset;
    if (literal_at > AETHER_CC_CODE_BYTES ||
        data->data_offset > AETHER_CC_CODE_BYTES - literal_at ||
        (data->data_offset && !data->data))
        return 2;
    for (int i = 1; i < state->nb_sections; ++i) {
        Section *section = state->sections[i];
        if (section != text && section != data &&
            (section->sh_flags & SHF_ALLOC) && section->data_offset)
            return 2;
    }
    size_t symbols = table->data_offset / sizeof(ElfW(Sym));
    unsigned char literals[AETHER_CC_CODE_BYTES] = {0};
    const ElfW(Sym) *main = NULL;
    for (size_t i = 1; i < symbols; ++i) {
        const ElfW(Sym) *symbol = (const ElfW(Sym) *)table->data + i;
        const char *name = aether_cc_symbol_name(table, symbol);
        if (!name || symbol->st_shndx == SHN_COMMON)
            return 2;
        if (symbol->st_shndx == data->sh_num) {
            if (!aether_cc_literal(symbol, name, data))
                return 2;
            memset(literals + symbol->st_value, 1, symbol->st_size);
        } else if (symbol->st_shndx != SHN_UNDEF &&
                   ELFW(ST_TYPE)(symbol->st_info) == STT_OBJECT) {
            return 2;
        }
        if (!strcmp(name, "main")) {
            if (main || ELFW(ST_TYPE)(symbol->st_info) != STT_FUNC ||
                ELFW(ST_BIND)(symbol->st_info) != STB_GLOBAL ||
                symbol->st_shndx != text->sh_num ||
                symbol->st_value >= text->data_offset || !symbol->st_size ||
                symbol->st_size > text->data_offset - symbol->st_value)
                return 2;
            main = symbol;
        }
    }
    if (!main)
        return 2;
    for (size_t i = 0; i < data->data_offset; ++i)
        if (!literals[i] && data->data[i])
            return 2;
    unsigned char output[AETHER_CC_SLOT_BYTES] = {0};
    unsigned char *code = output + AETHER_CC_HEADER_BYTES;
    memcpy(code, text->data, text->data_offset);
    if (data->data_offset)
        memcpy(code + literal_at, data->data, data->data_offset);
    Section *relocations = text->reloc;
    if (relocations) {
        if (relocations->sh_type != SHT_RELA || relocations->link != table ||
            relocations->sh_info != text->sh_num ||
            relocations->data_offset % sizeof(ElfW_Rel) ||
            (relocations->data_offset && !relocations->data))
            return 2;
        for (size_t at = 0; at < relocations->data_offset; at += sizeof(ElfW_Rel)) {
            const ElfW_Rel *relocation = (const ElfW_Rel *)(relocations->data + at);
            size_t index = ELFW(R_SYM)(relocation->r_info);
            unsigned type = ELFW(R_TYPE)(relocation->r_info);
            if ((type != R_X86_64_PC32 && type != R_X86_64_PLT32) ||
                !index || index >= symbols || relocation->r_offset > text->data_offset ||
                4U > text->data_offset - relocation->r_offset)
                return 2;
            const ElfW(Sym) *symbol = (const ElfW(Sym) *)table->data + index;
            uint32_t target;
            if (symbol->st_shndx == SHN_UNDEF) {
                const char *name = aether_cc_symbol_name(table, symbol);
                if (!name || !aether_cc_export(name, &target))
                    return 2;
            } else if (symbol->st_shndx == text->sh_num) {
                if (symbol->st_value >= text->data_offset)
                    return 2;
                target = AETHER_CC_HEADER_BYTES + (uint32_t)symbol->st_value;
            } else if (symbol->st_shndx == data->sh_num) {
                if (symbol->st_value >= data->data_offset)
                    return 2;
                target = AETHER_CC_HEADER_BYTES + (uint32_t)(literal_at + symbol->st_value);
            } else {
                return 2;
            }
            /* All virtual positions are relative to the immutable slot. RELA
             * carries the complete signed addend, including call's -4. */
            if (relocation->r_addend < -(int64_t)AETHER_CC_SLOT_BYTES ||
                relocation->r_addend > AETHER_CC_SLOT_BYTES)
                return 2;
            int64_t value = (int64_t)target + relocation->r_addend -
                            (AETHER_CC_HEADER_BYTES + (int64_t)relocation->r_offset);
            if (value < INT32_MIN || value > INT32_MAX)
                return 2;
            uint32_t encoded = (uint32_t)(int32_t)value;
            for (unsigned byte = 0; byte < 4; ++byte)
                code[relocation->r_offset + byte] = (unsigned char)(encoded >> (8U * byte));
        }
    }
    size_t length = literal_at + data->data_offset;
    memcpy(output, "AETC0002", 8);
    output[8] = (unsigned char)length;
    output[9] = (unsigned char)(length >> 8);
    output[10] = (unsigned char)main->st_value;
    output[11] = (unsigned char)(main->st_value >> 8);
    uint32_t checksum = aether_cc_checksum(output, code, length);
    for (unsigned byte = 0; byte < 4; ++byte)
        output[12 + byte] = (unsigned char)(checksum >> (8U * byte));
    size_t size = AETHER_CC_HEADER_BYTES + length;
    return fwrite(output, 1, size, stdout) == size && !fflush(stdout) ? 0 : 2;
}
#endif
