/* SPDX-License-Identifier: BSD-2-Clause */
/* Complete bounded snapshot of one held directory. OpenZFS owns ZAP traversal.
 * The caller excludes mutations/export until this synchronous borrow returns.
 * No name is published before explicit EOF. No object identity leaves this API.
 */
#define QUERY_DIRECTORY_ENTRIES 16
#define QUERY_DIRECTORY_BYTES 4096

int aether_zpl_directory_entries(aether_zpl_view *view, uint64_t object,
                                  uint64_t generation, unsigned char *out,
                                  size_t capacity, size_t *length)
{
    if (!out || !length)
        return EINVAL;
    *length = 0;
    if (capacity != QUERY_DIRECTORY_BYTES)
        return EINVAL;
    memset(out, 0, capacity);
    if (!view || !object || !generation)
        return EINVAL;
    aether_zpl_node directory = {0};
    int error = aether_zpl_directory(view, object, generation, &directory);
    if (error)
        return error;
    zap_attribute_t *entry = zap_attribute_alloc();
    if (!entry)
        return ENOMEM;
    zap_cursor_t cursor;
    zap_cursor_init(&cursor, view->os, object);
    unsigned count = 0;
    size_t at = 8;
    size_t positions[QUERY_DIRECTORY_ENTRIES] = {0};
    size_t lengths[QUERY_DIRECTORY_ENTRIES] = {0};
    for (;;) {
        error = zap_cursor_retrieve(&cursor, entry);
        if (error == ENOENT) {
            error = 0;
            break;
        }
        if (error)
            break;
        if (count == QUERY_DIRECTORY_ENTRIES) {
            error = ENOSPC;
            break;
        }
        uint64_t value = entry->za_first_integer;
        size_t n = strnlen(entry->za_name, 256);
        if (entry->za_integer_length != 8 || entry->za_num_integers != 1 ||
            ((value >> 48) & 0xfff) || !ZFS_DIRENT_OBJ(value) ||
            !n || n > 255 || memchr(entry->za_name, '/', n) ||
            (n == 1 && entry->za_name[0] == '.') ||
            (n == 2 && !memcmp(entry->za_name, "..", 2))) {
            error = EIO;
            break;
        }
        if (4 + n > capacity - at) {
            error = ENOSPC;
            break;
        }
        for (unsigned i = 0; i < count; ++i) {
            if (lengths[i] == n && !memcmp(out + positions[i], entry->za_name, n)) {
                error = EIO;
                break;
            }
        }
        if (error)
            break;
        out[at] = (unsigned char)n;
        out[at + 1] = (unsigned char)(n >> 8);
        out[at + 2] = (unsigned char)ZFS_DIRENT_TYPE(value);
        positions[count] = at + 4;
        lengths[count] = n;
        memcpy(out + at + 4, entry->za_name, n);
        at += 4 + n;
        ++count;
        zap_cursor_advance(&cursor);
    }
    zap_cursor_fini(&cursor);
    zap_attribute_free(entry);
    if (error) {
        memset(out, 0, capacity);
        return error;
    }
    out[0] = (unsigned char)count;
    *length = at;
    return 0;
}
