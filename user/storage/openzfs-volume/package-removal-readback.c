/* SPDX-License-Identifier: BSD-2-Clause */
/* Independent original OpenZFS reader. No removal implementation is linked.
 * Existing home helpers supply SA decoding and canonical metadata hashing.
 */
#include "package-removal-readback.h"
#include "home-recovery-probe.c"
#include "package-removal-pins.h"
#define NODE_COUNT 22
#define HASH_CHUNK 65536
#define INTENT_BYTES (72 + 24 * 16 + 1221)
struct removal_reader {
    struct home_workspace home;
    unsigned char hash_buffer[HASH_CHUNK];
    aether_zpl_node nodes[NODE_COUNT];
    unsigned char intent[INTENT_BYTES];
    unsigned char progress[41];
    SHA2_CTX observed, preserved;
};
#if !REMOVAL_DEVELOPMENT
static const unsigned parents[NODE_COUNT] = {
    22, 0, 0, 2, 2, 0, 0, 0, 3, 5, 9, 10, 11, 11, 13, 14, 12, 15, 0, 0, 19, 19};
static const char *const names[NODE_COUNT] = {
    "pkg",       ".pkg-mgr-root", "state",   "packages",      "world",
    "stage",     "input",         "output",  "bytecount.tsv", "bytecount",
    "usr",       "local",         "bin",     "share",         "licenses",
    "bytecount", "bytecount",     "LICENSE", "removals",      ".removal",
    "intent",    "progress"};
static const unsigned modes[NODE_COUNT] = {
    040700,  0100600, 040700, 040700, 0100600, 040700, 0100600, 0100600,
    0100600, 040700,  040700, 040700, 040700,  040700, 040700,  040700,
    0100755, 0100644, 040700, 040700, 0100600, 0100600};
static const unsigned removal_order[9] = {16, 17, 15, 14, 12, 13, 11, 10, 9};
static uint64_t reader_u64(const unsigned char *p)
{
    uint64_t value = 0;
    for (unsigned i = 0; i < 8; ++i)
        value |= (uint64_t)p[i] << (8 * i);
    return value;
}
#endif
static void reader_put(unsigned char *p, uint64_t value)
{
    for (unsigned i = 0; i < 8; ++i)
        p[i] = (unsigned char)(value >> (8 * i));
}
#if !REMOVAL_DEVELOPMENT
static int reader_bytes(aether_zpl_view *view, aether_zpl_node node,
                        unsigned char *buffer, size_t size)
{
    size_t n = 0;
    unsigned char eof;
    if (node.size != size || size > 4096)
        return EIO;
    int error = aether_zpl_read(view, node.object, node.generation, 0, buffer,
                                size, &n);
    if (!error && n != size)
        error = EIO;
    if (!error)
        error = home_eof(view, node, size, &eof);
    return error;
}
#endif
/* The SPA is exclusively read-only. The caller has already looked up and
 * validated this file. Hash each range directly through the original DMU
 * instead of reopening its SA handle for every 4 KiB page. Revalidate the
 * identity, type and size at EOF before counting the digest. */
static int reader_hash(aether_zpl_view *view, aether_zpl_node node,
                       unsigned char buffer[HASH_CHUNK],
                       const unsigned char *expected, SHA2_CTX *observed)
{
    if (!S_ISREG(node.mode) || node.size > 1048576)
        return EIO;
    SHA2_CTX hash;
    SHA2Init(SHA256, &hash);
    for (uint64_t off = 0; off < node.size;) {
        size_t want = node.size - off < HASH_CHUNK ? (size_t)(node.size - off)
                                                   : HASH_CHUNK;
        int error = dmu_read(view->os, node.object, off, want, buffer,
                             DMU_READ_NO_PREFETCH);
        if (error)
            return error;
        SHA2Update(&hash, buffer, want);
        off += want;
    }
    aether_zpl_node after = {0};
    uint64_t parent = 0;
    int status = aether_zpl_load(view, node.object, &after, &parent);
    if (status || after.generation != node.generation ||
        after.size != node.size || after.mode != node.mode)
        return status ? status : EIO;
    unsigned char digest[32];
    SHA2Final(digest, &hash);
    if (expected && memcmp(expected, digest, 32))
        return EIO;
    int error = home_eof(view, node, node.size, buffer);
    if (!error)
        home_hash_blob(observed, digest, 32);
    return error;
}
#if !REMOVAL_DEVELOPMENT
struct preserved_names {
    char names[16][256];
};
static int reader_preserve(aether_zpl_view *view, aether_zpl_node node,
                           struct removal_reader *w, unsigned depth,
                           unsigned *objects)
{
    if (depth > 4 || ++*objects > 32)
        return EFBIG;
    int error = home_metadata_read(view, node.object, &w->home.metadata);
    if (error)
        return error;
    home_hash_metadata(&w->preserved, 100 + depth, node.object,
                       &w->home.metadata);
    if (S_ISREG(node.mode)) {
        if (node.size > 1048576)
            return EFBIG;
        return reader_hash(view, node, w->hash_buffer, NULL, &w->preserved);
    }
    if (!S_ISDIR(node.mode))
        return ENOTSUP;
    struct preserved_names *nameset = kmem_zalloc(sizeof(*nameset), KM_NOSLEEP);
    if (!nameset)
        return ENOMEM;
    zap_cursor_t cursor;
    zap_attribute_t *entry = zap_attribute_alloc();
    if (!entry) {
        kmem_free(nameset, sizeof(*nameset));
        return ENOMEM;
    }
    zap_cursor_init(&cursor, view->os, node.object);
    unsigned count = 0;
    for (;;) {
        error = zap_cursor_retrieve(&cursor, entry);
        if (error == ENOENT) {
            error = 0;
            break;
        }
        if (error)
            break;
        size_t n = strnlen(entry->za_name, 256);
        uint64_t value = entry->za_first_integer;
        if (count == 16 || !n || n == 256 || strchr(entry->za_name, '/') ||
            !strcmp(entry->za_name, ".") || !strcmp(entry->za_name, "..") ||
            entry->za_integer_length != 8 || entry->za_num_integers != 1 ||
            ((value >> 48) & 0xfff) || !ZFS_DIRENT_OBJ(value) ||
            (ZFS_DIRENT_TYPE(value) != 4 && ZFS_DIRENT_TYPE(value) != 8)) {
            error = EIO;
            break;
        }
        unsigned at = count;
        while (at && strcmp(nameset->names[at - 1], entry->za_name) > 0) {
            memcpy(nameset->names[at], nameset->names[at - 1], 256);
            --at;
        }
        if ((at && !strcmp(nameset->names[at - 1], entry->za_name)) ||
            (at < count && !strcmp(nameset->names[at], entry->za_name))) {
            error = EIO;
            break;
        }
        memcpy(nameset->names[at], entry->za_name, n + 1);
        ++count;
        zap_cursor_advance(&cursor);
    }
    zap_cursor_fini(&cursor);
    zap_attribute_free(entry);
    if (!error && node.size != count + 2)
        error = EIO;
    for (unsigned i = 0; !error && i < count; ++i) {
        aether_zpl_node child = {0};
        size_t n = strlen(nameset->names[i]);
        home_hash_blob(&w->preserved, nameset->names[i], n);
        error = aether_zpl_lookup(view, node.object, node.generation,
                                  (const unsigned char *)nameset->names[i], n,
                                  &child);
        if (!error)
            error = reader_preserve(view, child, w, depth + 1, objects);
    }
    kmem_free(nameset, sizeof(*nameset));
    return error;
}
#endif
#if REMOVAL_DEVELOPMENT
#include "development-removal-readback.inc"
#else
int aether_package_removal_readback(
    spa_t *spa, struct aether_package_removal_observation *out)
{
    if (!out)
        return EINVAL;
    memset(out, 0, sizeof(*out));
    if (!spa || spa_writeable(spa) || REMOVAL_CHECKPOINT > 13)
        return EROFS;
    struct removal_reader *w = kmem_zalloc(sizeof(*w), KM_NOSLEEP);
    if (!w)
        return ENOMEM;
    aether_zpl_view *view = NULL;
    int error = aether_zpl_open(spa, "testpool_zstd/x86_64", &view);
    aether_zpl_node root = {0}, original = {0};
    if (!error)
        error = aether_zpl_root(view, &root);
    if (!error)
        error = home_count(view, root.object, 4);
    if (!error)
        error = aether_zpl_lookup(view, root.object, root.generation,
                                  (const unsigned char *)"zstd", 4, &original);
    SHA2Init(SHA256, &w->observed);
    SHA2Init(SHA256, &w->preserved);
    if (!error &&
        (original.mode != (S_IFREG | 0755) || original.size != 780248))
        error = EIO;
    /* Both bounded observations validate the complete transaction. Split
     * unrelated content over two cold imports of the same stopped bytes. */
    if (REMOVAL_TOOLS) {
        unsigned objects = 0;
        const char *const unrelated[2] = {"pm", "bundle"};
        for (unsigned i = 0; !error && i < 2; ++i) {
            aether_zpl_node child = {0};
            error = aether_zpl_lookup(view, root.object, root.generation,
                                      (const unsigned char *)unrelated[i],
                                      strlen(unrelated[i]), &child);
            if (!error && !S_ISDIR(child.mode))
                error = EIO;
            if (!error)
                error = reader_preserve(view, child, w, 0, &objects);
        }
    } else {
        if (!error)
            error = reader_hash(view, original, w->hash_buffer, REMOVAL_ZSTD,
                                &w->preserved);
        if (!error)
            error =
                home_metadata_read(view, original.object, &w->home.metadata);
        if (!error)
            home_hash_metadata(&w->preserved, 1, original.object,
                               &w->home.metadata);
    }
    unsigned remaining[NODE_COUNT] = {0}, subdirs[NODE_COUNT] = {0};
    unsigned gone = REMOVAL_CHECKPOINT > 3 ? REMOVAL_CHECKPOINT - 3 : 0;
    if (gone > 9)
        gone = 9;
    char receipt[65];
    for (unsigned i = 0; i < 32; ++i) {
        receipt[i * 2] = "0123456789abcdef"[REMOVAL_INTENT[i] >> 4];
        receipt[i * 2 + 1] = "0123456789abcdef"[REMOVAL_INTENT[i] & 15];
    }
    receipt[64] = 0;
    for (unsigned index = 0; !error && index < NODE_COUNT; ++index) {
        /* Observe transaction before resolving its moved payload/record. */
        unsigned id = index < 8     ? index
                      : index < 12  ? index + 10
                      : index == 12 ? 8
                                    : index - 4;
        if (REMOVAL_CHECKPOINT == 0 && id >= 18)
            continue;
        unsigned skip = 0;
        for (unsigned j = 0; j < gone; ++j)
            if (id == removal_order[j])
                skip = 1;
        if (skip)
            continue;
        unsigned parent = parents[id];
        const char *name = names[id];
        if (id == 19 && REMOVAL_CHECKPOINT == 13) {
            parent = 18;
            name = receipt;
        }
        if (id == 8 && REMOVAL_CHECKPOINT >= 3) {
            parent = 19;
            name = "record";
        }
        if (id == 9 && REMOVAL_CHECKPOINT >= 2) {
            parent = 19;
            name = "payload";
        }
        aether_zpl_node base = parent == 22 ? root : w->nodes[parent];
        if (parent != 22) {
            if (!remaining[parent]) {
                error = EIO;
                break;
            }
            --remaining[parent];
        }
        aether_zpl_node *node = &w->nodes[id];
        error =
            aether_zpl_lookup(view, base.object, base.generation,
                              (const unsigned char *)name, strlen(name), node);
        if (error)
            break;
        if (node->mode != modes[id] || node->object == root.object) {
            error = EIO;
            break;
        }
        for (unsigned j = 0; j < NODE_COUNT; ++j)
            if (j != id && w->nodes[j].object == node->object)
                error = EIO;
        if (error)
            break;
        struct home_metadata *m = &w->home.metadata;
        error = home_metadata_read(view, node->object, m);
        if (error)
            break;
        if (m->parent != base.object || m->uid != 1000 || m->gid != 1000 ||
            m->generation != node->generation || m->mode != node->mode ||
            m->size != node->size || (!S_ISDIR(node->mode) && m->links != 1)) {
            error = EIO;
            break;
        }
        home_hash_metadata(&w->observed, id + 1, node->object, m);
        if (id == 1 || id == 4 || id == 6 || id == 7)
            home_hash_metadata(&w->preserved, id + 1, node->object, m);
        if (S_ISDIR(node->mode)) {
            if (parent != 22)
                ++subdirs[parent];
            if (node->size < 2 || node->size > 18) {
                error = EIO;
                break;
            }
            remaining[id] = (unsigned)node->size - 2;
            error = home_count(view, node->object, remaining[id]);
        } else {
            const unsigned char *hash = id == 8    ? REMOVAL_RECORD
                                        : id == 16 ? REMOVAL_BINARY
                                        : id == 17 ? REMOVAL_LICENSE
                                                   : NULL;
            if (node->size > 1048576) {
                error = EFBIG;
                break;
            }
            error =
                reader_hash(view, *node, w->hash_buffer, hash, &w->observed);
            if (!error && (id == 1 || id == 4 || id == 6 || id == 7)) {
                const char *text = id == 1   ? "pkg-mgr-fixture-v1\n"
                                   : id == 4 ? ""
                                   : id == 6 ? "abcdef"
                                             : "6\n";
                error = reader_bytes(view, *node, w->home.buffer, strlen(text));
                if (!error && memcmp(w->home.buffer, text, strlen(text)))
                    error = EIO;
                if (!error)
                    home_hash_blob(&w->preserved, text, strlen(text));
            }
            if (!error && id == 20)
                error = reader_bytes(view, *node, w->intent, INTENT_BYTES);
            if (!error && id == 21)
                error = reader_bytes(view, *node, w->progress, 41);
        }
    }
    for (unsigned i = 0; !error && i < NODE_COUNT; ++i) {
        if (remaining[i])
            error = EIO;
        if (w->nodes[i].object && S_ISDIR(w->nodes[i].mode)) {
            error =
                home_metadata_read(view, w->nodes[i].object, &w->home.metadata);
            if (!error && w->home.metadata.links != subdirs[i] + 2)
                error = EIO;
        }
    }
    if (!error && REMOVAL_CHECKPOINT) {
        unsigned char digest[32];
        SHA2_CTX h;
        SHA2Init(SHA256, &h);
        SHA2Update(&h, w->intent, INTENT_BYTES);
        SHA2Final(digest, &h);
        if (memcmp(digest, REMOVAL_INTENT, 32) ||
            memcmp(w->intent, "AERM0001", 8) ||
            memcmp(w->intent + 8, REMOVAL_RECORD, 32) ||
            memcmp(w->intent + 40, REMOVAL_OPERATION, 32) ||
            memcmp(w->progress, REMOVAL_INTENT, 32))
            error = EIO;
        for (unsigned i = 0; i < 9; ++i)
            if (w->progress[32 + i] != (i < gone ? 1 : 0))
                error = EIO;
        for (unsigned i = 0; i < NODE_COUNT; ++i)
            if (w->nodes[i].object &&
                (reader_u64(w->intent + 72 + i * 16) != w->nodes[i].object ||
                 reader_u64(w->intent + 80 + i * 16) != w->nodes[i].generation))
                error = EIO;
        if (reader_u64(w->intent + 72 + 22 * 16) != spa_guid(spa) ||
            reader_u64(w->intent + 80 + 22 * 16) !=
                dmu_objset_fsid_guid(view->os) ||
            reader_u64(w->intent + 72 + 23 * 16) != root.object ||
            reader_u64(w->intent + 80 + 23 * 16) != root.generation)
            error = EIO;
    }
    struct aether_package_removal_observation result = {0};
    if (!error) {
        reader_put(result.identity, spa_guid(spa));
        reader_put(result.identity + 8, dmu_objset_fsid_guid(view->os));
        reader_put(result.identity + 16, root.object);
        reader_put(result.identity + 24, root.generation);
        if (REMOVAL_CHECKPOINT)
            memcpy(result.intent, REMOVAL_INTENT, 32);
        SHA2Final(result.observed, &w->observed);
        SHA2Final(result.preserved, &w->preserved);
    }
    aether_zpl_close(&view);
    if (view)
        error = EIO;
    if (!error)
        *out = result;
    memset(w, 0, sizeof(*w));
    kmem_free(w, sizeof(*w));
    return error;
}

#endif
