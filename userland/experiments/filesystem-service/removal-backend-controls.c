/* SPDX-License-Identifier: BSD-2-Clause */
/* Execute the actual confirmed cleanup body with controlled OpenZFS leaves. */
#define main import_controls_main
#include "import-backend-controls.c"
#undef main
#define DMU_READ_NO_PREFETCH 0
#define DMU_OBJECT_END UINT64_MAX
static unsigned char progress_bytes[41], expected_pin[32];
static unsigned writes, freed, held_write, read_error;
typedef struct {
    uint64_t doi_max_offset;
} dmu_object_info_t;
static int dmu_object_info(int os, uint64_t object, dmu_object_info_t *info)
{
    (void)os;
    assert(object == 4);
    info->doi_max_offset = 4096;
    return 0;
}
static uint64_t spa_guid(int spa)
{
    (void)spa;
    return 17;
}
static uint64_t dmu_objset_fsid_guid(int os)
{
    (void)os;
    return 23;
}
static int dmu_read(int os, uint64_t object, uint64_t offset, size_t n,
                    void *out, int flags)
{
    (void)os;
    assert(object == 6 && !offset && n == 41 && !flags);
    memcpy(out, progress_bytes, n);
    return read_error;
}
static void dmu_tx_hold_free(dmu_tx_t *tx, uint64_t object, uint64_t offset,
                             uint64_t end)
{
    assert(tx == &transaction && object == 4 && !offset &&
           end == DMU_OBJECT_END);
}
static void dmu_tx_mark_netfree(dmu_tx_t *tx) { assert(tx == &transaction); }
static void dmu_tx_hold_write(dmu_tx_t *tx, uint64_t object, uint64_t offset,
                              size_t n)
{
    assert(tx == &transaction && object == 6 && offset >= 32 && offset < 41 &&
           n == 1);
    ++held_write;
}
static int dmu_object_free(int os, uint64_t object, dmu_tx_t *tx)
{
    (void)os;
    assert(object == 4 && tx->assigned);
    ++freed;
    return effect();
}
static int zap_destroy(int os, uint64_t object, dmu_tx_t *tx)
{
    return dmu_object_free(os, object, tx);
}
static void dmu_write(int os, uint64_t object, uint64_t offset, size_t n,
                      const void *data, dmu_tx_t *tx, int flags)
{
    (void)os;
    assert(object == 6 && n == 1 && tx == &transaction && tx->assigned &&
           !flags && freed == 1 && held_write == 1);
    assert(offset >= 32 && offset < 41);
    memcpy(progress_bytes + offset, data, n);
    ++writes;
}
#include "../../../user/storage/openzfs-volume/zpl-removal.inc"
static const char *const leaves[] = {"bytecount", "LICENSE", "bytecount",
                                     "licenses",  "bin",     "share",
                                     "local",     "usr",     "payload"};
static void prepare(unsigned step)
{
    setup(0);
    memset(expected_pin, 0xa5, 32);
    memcpy(progress_bytes, expected_pin, 32);
    for (unsigned i = 0; i < 9; ++i)
        progress_bytes[32 + i] = i < step;
    writes = freed = held_write = read_error = 0;
    nodes[2].entries_count = 0;
    nodes[2].node.size = 2;
    nodes[2].links = 2;
    node(4, 2,
         step >= 2 ? S_IFDIR | 0700 : S_IFREG | (step == 0 ? 0755 : 0644));
    entry(2, leaves[step], 4);
    node(6, 3, S_IFREG | 0600);
    nodes[6].node.size = 41;
    entry(3, "progress", 6);
}
static int cleanup(unsigned step, aether_zpl_write_result *out)
{
    return aether_zpl_remove_confirmed(
        &view, 2, 2, (const unsigned char *)leaves[step], strlen(leaves[step]),
        4, 4, 1, 0, 6, 6, expected_pin, step, out);
}
int main(void)
{
    aether_zpl_write_result out;
    static const unsigned char abc_sha[32] = {
        0xba, 0x78, 0x16, 0xbf, 0x8f, 0x01, 0xcf, 0xea, 0x41, 0x41, 0x40,
        0xde, 0x5d, 0xae, 0x22, 0x23, 0xb0, 0x03, 0x61, 0xa3, 0x96, 0x17,
        0x7a, 0x9c, 0xb4, 0x10, 0xff, 0x61, 0xf2, 0x00, 0x15, 0xad};
    unsigned char digest[32];
    aether_zpl_removal_hash((const unsigned char *)"abc", 3, digest);
    assert(!memcmp(digest, abc_sha, 32));
    aether_zpl_removal_hash(NULL, 1, digest);
    for (unsigned i = 0; i < 32; ++i)
        assert(!digest[i]);
    aether_zpl_removal_hash((const unsigned char *)"abc", 4097, digest);
    for (unsigned i = 0; i < 32; ++i)
        assert(!digest[i]);
    uint64_t p, d;
    prepare(0);
    assert(!aether_zpl_removal_identity(&view, &p, &d) && p == 17 && d == 23);
    assert(aether_zpl_removal_identity(NULL, &p, &d) == EINVAL && !p && !d);
    for (unsigned step = 0; step < 9; ++step) {
        prepare(step);
        assert(!cleanup(step, &out));
        balanced();
        assert(writes == 1 && freed == 1 && commits == 1 &&
               out.state == AETHER_ZPL_SYNCED && !out.bytes_staged);
        assert(!nodes[2].entries_count && nodes[2].node.size == 2 &&
               nodes[2].links == 2);
        for (unsigned i = 0; i < 9; ++i)
            assert(progress_bytes[32 + i] == (i <= step));
        unsigned total = mutations;
        for (unsigned failure = 1; failure <= total; ++failure) {
            prepare(step);
            fail_at = failure;
            assert(cleanup(step, &out) == EIO);
            balanced();
            assert(!writes && !progress_bytes[32 + step] && commits == 1 &&
                   out.state == AETHER_ZPL_COMMITTED);
        }
        prepare(step);
        sync_error = EIO;
        assert(cleanup(step, &out) == EIO && writes == 1 &&
               out.state == AETHER_ZPL_COMMITTED);
        balanced();
        prepare(step);
        bind_error = EIO;
        assert(cleanup(step, &out) == EIO && !writes && !mutations);
        balanced();
        prepare(step);
        assign_error = ENOSPC;
        assert(cleanup(step, &out) == ENOSPC && !writes && !commits &&
               aborts == 1 && !out.state);
        balanced();
        prepare(step);
        progress_bytes[0] ^= 1;
        assert(cleanup(step, &out) == ESTALE && !assignments);
        balanced();
        prepare(step);
        progress_bytes[32 + step] = 1;
        assert(cleanup(step, &out) == ESTALE && !assignments);
        balanced();
        prepare(step);
        nodes[6].node.generation++;
        assert(cleanup(step, &out) == ESTALE && !assignments);
        balanced();
        prepare(step);
        nodes[4].node.generation++;
        assert(cleanup(step, &out) == ESTALE && !assignments);
        balanced();
        prepare(step);
        nodes[6].links++;
        assert(cleanup(step, &out) == ENOTSUP && !assignments);
        balanced();
        prepare(step);
        read_error = EIO;
        assert(cleanup(step, &out) == EIO && !assignments);
        balanced();
        prepare(step);
        nodes[4].parent = 3;
        assert(cleanup(step, &out) == ESTALE && !assignments);
        balanced();
        prepare(step);
        nodes[4].node.mode ^= 1;
        assert(cleanup(step, &out) && !assignments);
        balanced();
        if (step >= 2) {
            prepare(step);
            node(7, 4, S_IFREG | 0600);
            entry(4, "extra", 7);
            assert(cleanup(step, &out) == ENOTEMPTY && !assignments);
            balanced();
        }
        if (step) {
            prepare(step);
            progress_bytes[31 + step] = 0;
            assert(cleanup(step, &out) == ESTALE && !assignments);
            balanced();
        }
    }
    prepare(0);
    assert(aether_zpl_remove_confirmed(
               &view, 2, 2, (const unsigned char *)"other", 5, 4, 4, 1, 0, 6, 6,
               expected_pin, 0, &out) == EINVAL &&
           !assignments);
    puts("REMOVAL_BACKEND_ACTUAL_BODY_PASS nine effects, prefix and stale "
         "denials, every assigned failure and lost sync");
    return 0;
}
