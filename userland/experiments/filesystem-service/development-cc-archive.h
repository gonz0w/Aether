/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DEVELOPMENT_CC_ARCHIVE_H
#define AETHER_DEVELOPMENT_CC_ARCHIVE_H

/* The native librarian writes ordinary ar containers with deterministic
 * short-name headers and checked AETO0001 members. Symbol indexes and extended
 * filenames are outside this bounded format. Every member is checked before
 * selection, including members that will not be linked. */
#define AECC_AR_MEMBERS 8U
#define AECC_AR_HEADER 60U
struct aecc_archive_member {
    const unsigned char *bytes;
    size_t size;
    struct aecc_object object;
    int selected;
};
static int aecc_member_name(const char *name, size_t length)
{
    if (length < 3 || length > 15 || name[length - 2] != '.' || name[length - 1] != 'o') return 0;
    for (size_t i = 0; i < length; ++i) {
        unsigned char c = (unsigned char)name[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '_' || (i && (c == '.' || c == '-')))) return 0;
        if (i && c == '.' && name[i - 1] == '.') return 0;
    }
    return 1;
}
static void aecc_ar_size(unsigned char *out, size_t size)
{
    unsigned digits = 1;
    for (size_t n = size; n >= 10; n /= 10) ++digits;
    while (digits) { out[--digits] = '0' + size % 10; size /= 10; }
}
static int aecc_archive(const char *const *names, const unsigned char *const *bytes,
                        const size_t *sizes, unsigned count)
{
    if (!count || count > AECC_AR_MEMBERS) return 2;
    size_t total = 8;
    for (unsigned i = 0; i < count; ++i) {
        struct aecc_object object;
        if (!aecc_member_name(names[i], strlen(names[i])) ||
            !aecc_object_read(&object, bytes[i], sizes[i]) ||
            sizes[i] + (sizes[i] & 1) + AECC_AR_HEADER > AETHER_CC_SLOT_BYTES - total) return 2;
        for (unsigned j = 0; j < i; ++j) if (!strcmp(names[i], names[j])) return 2;
        total += AECC_AR_HEADER + sizes[i] + (sizes[i] & 1);
    }
    unsigned char *output = malloc(total);
    if (!output) return 2;
    memcpy(output, "!<arch>\n", 8);
    size_t at = 8;
    for (unsigned i = 0; i < count; ++i) {
        unsigned char *header = output + at;
        memset(header, ' ', AECC_AR_HEADER);
        size_t length = strlen(names[i]);
        memcpy(header, names[i], length); header[length] = '/';
        memcpy(header + 16, "0           0     0     100644  ", 32);
        aecc_ar_size(header + 48, sizes[i]);
        memcpy(header + 58, "`\n", 2);
        at += AECC_AR_HEADER;
        memcpy(output + at, bytes[i], sizes[i]); at += sizes[i];
        if (sizes[i] & 1) output[at++] = '\n';
    }
    int result = aecc_emit(output, total);
    free(output);
    return result;
}
static int aecc_archive_read(struct aecc_archive_member *members, unsigned *count,
                             const unsigned char *raw, size_t size)
{
    if (!raw || size < 8 || size > AETHER_CC_SLOT_BYTES || memcmp(raw, "!<arch>\n", 8)) return 0;
    const unsigned char *names[AECC_AR_MEMBERS];
    size_t lengths[AECC_AR_MEMBERS];
    unsigned used = 0;
    size_t at = 8;
    while (at < size) {
        if (used == AECC_AR_MEMBERS || size - at < AECC_AR_HEADER) return 0;
        const unsigned char *header = raw + at;
        size_t length = 0;
        while (length < 16 && header[length] != '/') ++length;
        if (!aecc_member_name((const char *)header, length)) return 0;
        for (size_t i = length + 1; i < 16; ++i) if (header[i] != ' ') return 0;
        for (unsigned i = 0; i < used; ++i)
            if (lengths[i] == length && !memcmp(names[i], header, length)) return 0;
        if (memcmp(header + 16, "0           0     0     100644  ", 32) ||
            memcmp(header + 58, "`\n", 2) || header[48] < '1' || header[48] > '9') return 0;
        size_t bytes = 0;
        unsigned digit = 48;
        for (; digit < 58 && header[digit] >= '0' && header[digit] <= '9'; ++digit) {
            bytes = bytes * 10 + header[digit] - '0';
            if (bytes > AETHER_CC_SLOT_BYTES) return 0;
        }
        for (; digit < 58; ++digit) if (header[digit] != ' ') return 0;
        at += AECC_AR_HEADER;
        if (bytes > size - at || !aecc_object_read(&members[used].object, raw + at, bytes)) return 0;
        members[used].bytes = raw + at; members[used].size = bytes; members[used].selected = 0;
        names[used] = header; lengths[used++] = length;
        at += bytes;
        if (bytes & 1) {
            if (at == size || raw[at] != '\n') return 0;
            ++at;
        }
    }
    *count = used;
    return used != 0;
}
static int aecc_defined(const struct aecc_object *objects, unsigned count, const char *name)
{
    for (unsigned i = 0; i < count; ++i) for (unsigned j = 0; j < objects[i].count; ++j) {
        const unsigned char *symbol = aecc_symbol(&objects[i], j);
        if (symbol[3] >> 4 == STB_GLOBAL && symbol[2] &&
            !strcmp(name, aecc_name(&objects[i], j))) return 1;
    }
    return 0;
}
static int aecc_member_needed(const struct aecc_object *objects, unsigned count,
                              const struct aecc_object *candidate)
{
    for (unsigned n = 0; n < candidate->count; ++n) {
        const unsigned char *definition = aecc_symbol(candidate, n);
        if (definition[3] >> 4 != STB_GLOBAL || !definition[2]) continue;
        const char *name = aecc_name(candidate, n);
        if (aecc_defined(objects, count, name)) continue;
        if (!strcmp(name, "main")) return 1;
        for (unsigned i = 0; i < count; ++i) for (unsigned j = 0; j < objects[i].relocations_count; ++j) {
            unsigned index = aecc_word(objects[i].relocations + j * AECC_OBJECT_ROW + 4);
            const unsigned char *symbol = aecc_symbol(&objects[i], index);
            if (symbol[3] >> 4 == STB_GLOBAL && !symbol[2] &&
                !strcmp(name, aecc_name(&objects[i], index))) return 1;
        }
    }
    return 0;
}
static int aecc_link_inputs(const char *const *names, const unsigned char *const *bytes,
                            const size_t *sizes, unsigned count)
{
    if (!count || count > 8) return 2;
    struct aecc_archive_member *members = calloc(count * AECC_AR_MEMBERS, sizeof *members);
    if (!members) return 2;
    const unsigned char *selected[8];
    size_t lengths[8];
    struct aecc_object objects[8];
    unsigned used = 0, available = 0;
    int result = 2;
    for (unsigned i = 0; i < count; ++i) {
        size_t length = strlen(names[i]);
        if (length < 3 || names[i][length - 2] != '.') goto done;
        if (names[i][length - 1] == 'a') {
            unsigned added;
            if (!aecc_archive_read(members + available, &added, bytes[i], sizes[i])) goto done;
            available += added;
        } else if (names[i][length - 1] == 'o') {
            if (!aecc_object_read(objects + used, bytes[i], sizes[i])) goto done;
            selected[used] = bytes[i]; lengths[used++] = sizes[i];
        } else goto done;
    }
    unsigned previous;
    do {
        previous = used;
        for (unsigned i = 0; i < available; ++i) {
            struct aecc_archive_member *member = members + i;
            if (member->selected || !aecc_member_needed(objects, used, &member->object)) continue;
            if (used == 8) goto done;
            member->selected = 1;
            selected[used] = member->bytes; lengths[used] = member->size;
            objects[used++] = member->object;
        }
    } while (previous != used);
    result = aether_cc_objects(selected, lengths, used);
done:
    free(members);
    return result;
}
#endif
