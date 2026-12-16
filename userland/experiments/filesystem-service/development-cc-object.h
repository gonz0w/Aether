/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DEVELOPMENT_CC_OBJECT_H
#define AETHER_DEVELOPMENT_CC_OBJECT_H

/* AETO0001 is a bounded intermediate owned by this compiler. All fields are
 * little endian. The 32-byte header carries text/data/BSS lengths, symbol and
 * relocation counts, string bytes, three alignments and a checksum. It is
 * followed by text, data, 16-byte symbols, 16-byte RELA entries and names.
 * Symbols carry name offset, section, ELF binding/type, value, size and four
 * reserved zero bytes. RELA carries offset, symbol index, source section, type
 * and a signed 64-bit addend. No host ABI structs are read from input bytes. */
#define AECC_OBJECT_HEADER 32U
#define AECC_OBJECT_ROW 16U
#define AECC_SYMBOLS 1024U
#define AECC_DATA_BYTES 32768U

static unsigned aecc_word(const unsigned char *p)
{
    return (unsigned)p[0] | (unsigned)p[1] << 8;
}
static uint32_t aecc_dword(const unsigned char *p)
{
    return (uint32_t)aecc_word(p) | (uint32_t)aecc_word(p + 2) << 16;
}
static void aecc_put(unsigned char *p, uint64_t value, unsigned bytes)
{
    for (unsigned i = 0; i < bytes; ++i) p[i] = (unsigned char)(value >> (i * 8));
}
static int aecc_alignment(unsigned align)
{
    return align && align <= 16 && !(align & (align - 1));
}
static unsigned aecc_align(unsigned value, unsigned align)
{
    return (value + align - 1) & ~(align - 1);
}
static uint32_t aecc_object_checksum(const unsigned char *raw, size_t size)
{
    uint32_t value = UINT32_C(2166136261);
    for (size_t i = 8; i < size; ++i)
        if (i < 28 || i >= 32) value = (value ^ raw[i]) * UINT32_C(16777619);
    return value;
}
struct aecc_object {
    const unsigned char *text, *data, *symbols, *relocations, *names;
    unsigned text_size, data_size, bss_size, count, relocations_count;
    unsigned text_align, data_align, bss_align;
    unsigned text_at, data_at, bss_at;
    uint32_t *targets;
};
static const unsigned char *aecc_symbol(const struct aecc_object *object, unsigned index)
{
    return object->symbols + index * AECC_OBJECT_ROW;
}
static const char *aecc_name(const struct aecc_object *object, unsigned index)
{
    return (const char *)object->names + aecc_word(aecc_symbol(object, index));
}
static int aecc_object_read(struct aecc_object *out, const unsigned char *raw, size_t size)
{
    if (!raw || size < AECC_OBJECT_HEADER || size > AETHER_CC_SLOT_BYTES ||
        memcmp(raw, "AETO0001", 8) || aecc_word(raw + 26) ||
        aecc_dword(raw + 28) != aecc_object_checksum(raw, size)) return 0;
    unsigned text = aecc_word(raw + 8), data = aecc_word(raw + 10), bss = aecc_word(raw + 12);
    unsigned count = aecc_word(raw + 14), relocations = aecc_word(raw + 16), names = aecc_word(raw + 18);
    unsigned ta = aecc_word(raw + 20), da = aecc_word(raw + 22), ba = aecc_word(raw + 24);
    size_t total = AECC_OBJECT_HEADER + (size_t)text + data +
                   AECC_OBJECT_ROW * ((size_t)count + relocations) + names;
    if (total != size || count > AECC_SYMBOLS || bss > AECC_DATA_BYTES ||
        data > AECC_DATA_BYTES - bss || !aecc_alignment(ta) ||
        !aecc_alignment(da) || !aecc_alignment(ba)) return 0;
    *out = (struct aecc_object){.text = raw + AECC_OBJECT_HEADER,
        .data = raw + AECC_OBJECT_HEADER + text, .text_size = text,
        .data_size = data, .bss_size = bss, .count = count,
        .relocations_count = relocations, .text_align = ta, .data_align = da, .bss_align = ba};
    out->symbols = out->data + data;
    out->relocations = out->symbols + AECC_OBJECT_ROW * count;
    out->names = out->relocations + AECC_OBJECT_ROW * relocations;
    unsigned cursor = 0;
    for (unsigned i = 0; i < count; ++i) {
        const unsigned char *symbol = aecc_symbol(out, i);
        unsigned section = symbol[2], info = symbol[3], type = info & 15, binding = info >> 4;
        unsigned value = aecc_dword(symbol + 4), bytes = aecc_dword(symbol + 8);
        if (aecc_word(symbol) != cursor || cursor >= names || aecc_dword(symbol + 12) ||
            binding > STB_GLOBAL || type > STT_FILE) return 0;
        const unsigned char *end = memchr(out->names + cursor, 0, names - cursor);
        if (!end || end - (out->names + cursor) > 255) return 0;
        unsigned length = (unsigned)(end - (out->names + cursor));
        cursor += length + 1;
        if ((!length && type != STT_SECTION) || section > 5) return 0;
        if (section == 5) {
            if (binding != STB_LOCAL || type != STT_FILE || value || bytes) return 0;
        } else if (type > STT_SECTION || type == STT_FILE) return 0;
        else if (section == 4) {
            if (binding != STB_GLOBAL || type != STT_OBJECT || !bytes ||
                bytes > AECC_DATA_BYTES || !aecc_alignment(value)) return 0;
        } else if (!section) {
            if (binding != STB_GLOBAL || value || bytes || type == STT_SECTION) return 0;
        } else {
            unsigned limit = section == 1 ? text : section == 2 ? data : bss;
            if (value > limit || bytes > limit - value ||
                (type == STT_FUNC && section != 1) || (type == STT_OBJECT && section == 1)) return 0;
        }
    }
    if (cursor != names) return 0;
    for (unsigned i = 0; i < relocations; ++i) {
        const unsigned char *rel = out->relocations + i * AECC_OBJECT_ROW;
        unsigned source = rel[6], type = rel[7], offset = aecc_dword(rel);
        unsigned limit = source == 1 ? text : data;
        uint64_t bits = 0;
        for (unsigned j = 0; j < 8; ++j) bits |= (uint64_t)rel[8 + j] << (8 * j);
        int64_t addend;
        memcpy(&addend, &bits, sizeof addend);
        if (aecc_word(rel + 4) >= count || (source != 1 && source != 2) ||
            (type != R_X86_64_PC32 && type != R_X86_64_PLT32 && type != R_X86_64_GOTPCREL) ||
            offset > limit || 4 > limit - offset || addend < -(int64_t)AECC_DATA_BYTES ||
            addend > AECC_DATA_BYTES) return 0;
        if (type == R_X86_64_GOTPCREL &&
            (source != 1 || offset < 3 || addend != -4 ||
             (out->text[offset - 3] != 0x48 && out->text[offset - 3] != 0x4c) ||
             out->text[offset - 2] != 0x8b || (out->text[offset - 1] & 0xc7) != 5 ||
             aecc_dword(out->text + offset))) return 0;
        for (unsigned j = 0; j < i; ++j) {
            const unsigned char *old = out->relocations + j * AECC_OBJECT_ROW;
            unsigned at = aecc_dword(old);
            if (old[6] == source && offset < at + 4 && at < offset + 4) return 0;
        }
    }
    return 1;
}
#endif
