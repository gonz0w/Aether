/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DEVELOPMENT_CC_LINK_H
#define AETHER_DEVELOPMENT_CC_LINK_H
#include "development-cc-object.h"

/* Included after pinned TinyCC and format helpers. Compiler sections and object
 * files are data. Successful final links publish a single checked V3 record. */
static const char *aether_cc_symbol_name(Section *table, const ElfW(Sym) *symbol)
{
    if (!table->link || symbol->st_name >= table->link->data_offset) return NULL;
    const char *name = (const char *)table->link->data + symbol->st_name;
    return memchr(name, 0, table->link->data_offset - symbol->st_name) ? name : NULL;
}
static int aether_cc_export(const char *name, uint32_t *address)
{
#define X(index, symbol) if (!strcmp(name, #symbol)) { *address = AETHER_CC_SLOT_BYTES + 8U * (index); return 1; }
#include "development-cc-exports.def"
#undef X
    return 0;
}
static const char *aecc_output;
static int aecc_emit(const unsigned char *bytes, size_t size)
{
    if (!aecc_output)
        return fwrite(bytes, 1, size, stdout) == size && !fflush(stdout) ? 0 : 2;
    /* Defer truncation until the complete result has passed validation. */
    int fd = open(aecc_output, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (fd < 0) return 2;
    while (size) {
        ssize_t n = write(fd, bytes, size);
        if (n <= 0 || (size_t)n > size) break;
        bytes += n;
        size -= (size_t)n;
    }
    return close(fd) || size ? 2 : 0;
}
static unsigned char *aecc_from_state(TCCState *state, size_t *size)
{
    Section *sections[3] = {state->text_section, state->data_section, state->bss_section};
    Section *table = state->symtab_section;
    if (!table || !table->data || !table->link || !table->link->data ||
        table->data_offset < sizeof(ElfW(Sym)) || table->data_offset % sizeof(ElfW(Sym))) return NULL;
    size_t count = table->data_offset / sizeof(ElfW(Sym)) - 1;
    size_t names = 0, relocations = 0;
    if (count > AECC_SYMBOLS) return NULL;
    for (int i = 1; i < state->nb_sections; ++i) {
        Section *s = state->sections[i];
        if (s != sections[0] && s != sections[1] && s != sections[2] &&
            (s->sh_flags & SHF_ALLOC) && s->data_offset) return NULL;
    }
    for (unsigned i = 0; i < 3; ++i) {
        Section *s = sections[i];
        if (!s || s->data_offset > UINT16_MAX ||
            !aecc_alignment(s->sh_addralign) || (i < 2 && s->data_offset && !s->data)) return NULL;
        Section *r = s->reloc;
        if (!r) continue;
        if (i == 2 || r->sh_type != SHT_RELA || r->link != table ||
            r->sh_info != s->sh_num || r->data_offset % sizeof(ElfW_Rel) ||
            (r->data_offset && !r->data)) return NULL;
        relocations += r->data_offset / sizeof(ElfW_Rel);
    }
    if (relocations > AETHER_CC_SLOT_BYTES / AECC_OBJECT_ROW) return NULL;
    for (size_t i = 1; i <= count; ++i) {
        const char *name = aether_cc_symbol_name(table, (const ElfW(Sym) *)table->data + i);
        if (!name || strlen(name) > 255) return NULL;
        names += strlen(name) + 1;
    }
    size_t total = AECC_OBJECT_HEADER + sections[0]->data_offset + sections[1]->data_offset +
                   AECC_OBJECT_ROW * (count + relocations) + names;
    if (total > AETHER_CC_SLOT_BYTES) return NULL;
    unsigned char *raw = calloc(1, total);
    if (!raw) return NULL;
    memcpy(raw, "AETO0001", 8);
    for (unsigned i = 0; i < 3; ++i) {
        aecc_put(raw + 8 + 2 * i, sections[i]->data_offset, 2);
        aecc_put(raw + 20 + 2 * i, sections[i]->sh_addralign, 2);
    }
    aecc_put(raw + 14, count, 2); aecc_put(raw + 16, relocations, 2); aecc_put(raw + 18, names, 2);
    unsigned char *text = raw + AECC_OBJECT_HEADER;
    unsigned char *data = text + sections[0]->data_offset;
    unsigned char *symbols = data + sections[1]->data_offset;
    unsigned char *rels = symbols + AECC_OBJECT_ROW * count;
    unsigned char *strings = rels + AECC_OBJECT_ROW * relocations;
    if (sections[0]->data_offset) memcpy(text, sections[0]->data, sections[0]->data_offset);
    if (sections[1]->data_offset) memcpy(data, sections[1]->data, sections[1]->data_offset);
    size_t cursor = 0;
    for (size_t i = 0; i < count; ++i) {
        const ElfW(Sym) *symbol = (const ElfW(Sym) *)table->data + i + 1;
        const char *name = aether_cc_symbol_name(table, symbol);
        unsigned section = 0;
        if (symbol->st_shndx == SHN_COMMON) section = 4;
        else if (symbol->st_shndx == SHN_ABS && ELFW(ST_TYPE)(symbol->st_info) == STT_FILE) section = 5;
        else if (symbol->st_shndx != SHN_UNDEF) {
            for (unsigned j = 0; j < 3; ++j) if (symbol->st_shndx == sections[j]->sh_num) section = j + 1;
            if (!section) goto invalid;
        }
        if (symbol->st_value > UINT32_MAX || symbol->st_size > UINT32_MAX) goto invalid;
        unsigned char *out = symbols + i * AECC_OBJECT_ROW;
        aecc_put(out, cursor, 2); out[2] = section; out[3] = symbol->st_info;
        aecc_put(out + 4, symbol->st_value, 4); aecc_put(out + 8, symbol->st_size, 4);
        size_t length = strlen(name) + 1;
        memcpy(strings + cursor, name, length); cursor += length;
    }
    cursor = 0;
    for (unsigned i = 0; i < 2; ++i) {
        Section *r = sections[i]->reloc;
        if (!r) continue;
        for (size_t at = 0; at < r->data_offset; at += sizeof(ElfW_Rel)) {
            const ElfW_Rel *rel = (const ElfW_Rel *)(r->data + at);
            size_t index = ELFW(R_SYM)(rel->r_info);
            unsigned type = ELFW(R_TYPE)(rel->r_info);
            if (!index || index > count || rel->r_offset > UINT32_MAX || type > 255) goto invalid;
            unsigned char *out = rels + cursor++ * AECC_OBJECT_ROW;
            aecc_put(out, rel->r_offset, 4); aecc_put(out + 4, index - 1, 2);
            out[6] = i + 1; out[7] = type; aecc_put(out + 8, (uint64_t)rel->r_addend, 8);
        }
    }
    aecc_put(raw + 28, aecc_object_checksum(raw, total), 4);
    struct aecc_object checked;
    if (!aecc_object_read(&checked, raw, total)) goto invalid;
    *size = total;
    return raw;
invalid:
    free(raw);
    return NULL;
}
static int aether_cc_object(TCCState *state)
{
    size_t size;
    unsigned char *raw = aecc_from_state(state, &size);
    if (!raw) return 2;
    int result = aecc_emit(raw, size);
    free(raw);
    return result;
}
static uint32_t aecc_address(const struct aecc_object *object, const unsigned char *symbol)
{
    unsigned section = symbol[2];
    uint32_t base = section == 1 ? 24 + object->text_at :
                    AETHER_CC_DATA_DELTA + (section == 2 ? object->data_at : object->bss_at);
    return base + aecc_dword(symbol + 4);
}
static int aether_cc_objects(const unsigned char *const *bytes, const size_t *sizes, unsigned count)
{
    if (!count || count > 8) return 2;
    struct aecc_object objects[8] = {{0}};
    unsigned text = 0, data = 0, symbols = 0;
    unsigned char *output = NULL;
    int result = 2;
    for (unsigned i = 0; i < count; ++i) {
        struct aecc_object *object = &objects[i];
        if (!aecc_object_read(object, bytes[i], sizes[i])) goto done;
        symbols += object->count;
        if (symbols > AECC_SYMBOLS) goto done;
        object->text_at = aecc_align(text, object->text_align);
        object->data_at = aecc_align(data, object->data_align);
        text = object->text_at + object->text_size;
        data = object->data_at + object->data_size;
        if (text > AETHER_CC_SLOT_BYTES - 24 || data > AECC_DATA_BYTES) goto done;
        object->targets = malloc((object->count ? object->count : 1) * sizeof(uint32_t));
        if (!object->targets) goto done;
        for (unsigned j = 0; j < object->count; ++j) object->targets[j] = UINT32_MAX;
    }
    unsigned writable = data;
    for (unsigned i = 0; i < count; ++i) {
        struct aecc_object *object = &objects[i];
        object->bss_at = aecc_align(writable, object->bss_align);
        writable = object->bss_at + object->bss_size;
        if (writable > AECC_DATA_BYTES) goto done;
    }
    unsigned main = UINT32_MAX;
    for (unsigned i = 0; i < count; ++i) for (unsigned j = 0; j < objects[i].count; ++j) {
        struct aecc_object *object = &objects[i];
        const unsigned char *symbol = aecc_symbol(object, j);
        unsigned section = symbol[2], type = symbol[3] & 15, binding = symbol[3] >> 4;
        if (section == 5) continue;
        if (!binding) { object->targets[j] = aecc_address(object, symbol); continue; }
        if (object->targets[j] != UINT32_MAX) continue;
        const char *name = aecc_name(object, j);
        unsigned definitions = 0, common_size = 0, common_align = 1;
        uint32_t target = UINT32_MAX;
        unsigned target_type = 0;
        for (unsigned k = 0; k < count; ++k) for (unsigned n = 0; n < objects[k].count; ++n) {
            const unsigned char *candidate = aecc_symbol(&objects[k], n);
            if (candidate[3] >> 4 != STB_GLOBAL || strcmp(name, aecc_name(&objects[k], n))) continue;
            if (candidate[2] == 4) {
                unsigned size = aecc_dword(candidate + 8), align = aecc_dword(candidate + 4);
                if (size > common_size) common_size = size;
                if (align > common_align) common_align = align;
            } else if (candidate[2]) {
                if (++definitions > 1) goto done;
                target = aecc_address(&objects[k], candidate);
                target_type = candidate[3] & 15;
                if (!strcmp(name, "main")) {
                    if (candidate[2] != 1 || target_type != STT_FUNC || !aecc_dword(candidate + 8)) goto done;
                    main = target - 24;
                }
            }
        }
        if (definitions && common_size && target_type != STT_OBJECT) goto done;
        if (!definitions && common_size) {
            writable = aecc_align(writable, common_align);
            if (common_size > AECC_DATA_BYTES - writable) goto done;
            target = AETHER_CC_DATA_DELTA + writable;
            writable += common_size;
            target_type = STT_OBJECT;
        }
        if (target == UINT32_MAX) {
            if (!aether_cc_export(name, &target)) continue;
            target_type = STT_FUNC;
        }
        for (unsigned k = 0; k < count; ++k) for (unsigned n = 0; n < objects[k].count; ++n) {
            const unsigned char *candidate = aecc_symbol(&objects[k], n);
            if (candidate[3] >> 4 == STB_GLOBAL && !strcmp(name, aecc_name(&objects[k], n))) {
                unsigned t = candidate[3] & 15;
                if (t && target_type && t != target_type) goto done;
                objects[k].targets[n] = target;
            }
        }
        (void)type;
    }
    if (!text || main >= text || data > AETHER_CC_SLOT_BYTES - 24 - text ||
        writable - data > UINT16_MAX ||
        AETHER_CC_DATA_DELTA % 16 || AETHER_CC_DATA_DELTA / 16 > UINT16_MAX) goto done;
    size_t size = 24 + text + data;
    output = calloc(1, size);
    if (!output) goto done;
    memcpy(output, "AETC0003", 8);
    aecc_put(output + 8, size - 16, 2); aecc_put(output + 10, main, 2);
    aecc_put(output + 16, text, 2); aecc_put(output + 18, data, 2);
    aecc_put(output + 20, writable - data, 2); aecc_put(output + 22, AETHER_CC_DATA_DELTA / 16, 2);
    for (unsigned i = 0; i < count; ++i) {
        struct aecc_object *object = &objects[i];
        unsigned char *to_text = output + 24 + object->text_at;
        unsigned char *to_data = output + 24 + text + object->data_at;
        memcpy(to_text, object->text, object->text_size);
        memcpy(to_data, object->data, object->data_size);
        for (unsigned j = 0; j < object->relocations_count; ++j) {
            const unsigned char *rel = object->relocations + j * AECC_OBJECT_ROW;
            unsigned offset = aecc_dword(rel), source = rel[6];
            uint32_t target = object->targets[aecc_word(rel + 4)];
            uint32_t place = source == 1 ? 24 + object->text_at + offset :
                                          AETHER_CC_DATA_DELTA + object->data_at + offset;
            uint64_t bits = 0;
            for (unsigned k = 0; k < 8; ++k) bits |= (uint64_t)rel[8 + k] << (8 * k);
            int64_t addend;
            memcpy(&addend, &bits, sizeof addend);
            int64_t value = (int64_t)target + addend - place;
            if (target == UINT32_MAX || value < INT32_MIN || value > INT32_MAX) goto done;
            /* TinyCC uses a RIP-relative MOV through a GOT entry for global
             * data addresses. The checked encoding can use LEA directly at
             * identical length, avoiding runtime pointers and a GOT. */
            if (rel[7] == R_X86_64_GOTPCREL) to_text[offset - 2] = 0x8d;
            aecc_put((source == 1 ? to_text : to_data) + offset, (uint32_t)(int32_t)value, 4);
        }
    }
    aecc_put(output + 12, aether_cc_checksum(output, output + 16, size - 16), 4);
    result = aecc_emit(output, size);
done:
    for (unsigned i = 0; i < count; ++i) free(objects[i].targets);
    free(output);
    return result;
}
static int aether_cc_link(TCCState *state)
{
    size_t size;
    unsigned char *raw = aecc_from_state(state, &size);
    if (!raw) return 2;
    const unsigned char *objects[] = {raw};
    int result = aether_cc_objects(objects, &size, 1);
    free(raw);
    return result;
}
#endif
