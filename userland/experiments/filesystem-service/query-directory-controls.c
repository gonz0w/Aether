/* SPDX-License-Identifier: BSD-2-Clause */
/* Exercise the actual query cursor body with controlled OpenZFS leaves. */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef struct { int os; } aether_zpl_view;
typedef struct { uint64_t object; } aether_zpl_node;
typedef struct { unsigned at; } zap_cursor_t;
typedef struct {
    uint64_t za_first_integer, za_integer_length, za_num_integers;
    char za_name[256];
} zap_attribute_t;
#define ZFS_DIRENT_OBJ(v) ((v) & UINT64_C(0x0000ffffffffffff))
#define ZFS_DIRENT_TYPE(v) ((v) >> 60)
static const char *names[17];
static unsigned nentries, fail_at, opened, closed, allocated, freed;
static int directory_error;
static int aether_zpl_directory(aether_zpl_view *view, uint64_t object,
    uint64_t generation, aether_zpl_node *out)
{
    (void)view;
    if (directory_error) return directory_error;
    if (object != 7 || generation != 9) return ESTALE;
    out->object = object;
    return 0;
}
static zap_attribute_t *zap_attribute_alloc(void)
{
    ++allocated;
    return calloc(1, sizeof(zap_attribute_t));
}
static void zap_attribute_free(zap_attribute_t *entry) { ++freed; free(entry); }
static void zap_cursor_init(zap_cursor_t *cursor, int os, uint64_t object)
{ (void)os; assert(object == 7); cursor->at = 0; ++opened; }
static void zap_cursor_advance(zap_cursor_t *cursor) { ++cursor->at; }
static void zap_cursor_fini(zap_cursor_t *cursor) { (void)cursor; ++closed; }
static int zap_cursor_retrieve(zap_cursor_t *cursor, zap_attribute_t *entry)
{
    if (cursor->at == fail_at) return EIO;
    if (cursor->at == nentries) return ENOENT;
    memset(entry, 0, sizeof(*entry));
    entry->za_integer_length = 8;
    entry->za_num_integers = 1;
    entry->za_first_integer = (UINT64_C(10) << 60) | (cursor->at + 20);
    strncpy(entry->za_name, names[cursor->at], sizeof(entry->za_name));
    return 0;
}
#include "../../../user/storage/openzfs-volume/zpl-query.inc"
static int snapshot(unsigned char out[4096], size_t *length)
{
    aether_zpl_view view = {0};
    memset(out, 0xa5, 4096);
    *length = 99;
    return aether_zpl_directory_entries(&view, 7, 9, out, 4096, length);
}
static void zero(const unsigned char out[4096])
{ for (unsigned i = 0; i < 4096; ++i) assert(out[i] == 0); }
int main(void)
{
    unsigned char out[4096];
    size_t length;
    fail_at = 99;
    assert(!snapshot(out, &length) && length == 8 && out[0] == 0);
    names[0] = "world"; names[1] = ".unexpected"; nentries = 2;
    assert(!snapshot(out, &length) && length == 32 && out[0] == 2);
    assert(out[8] == 5 && out[10] == 10 && !memcmp(out + 12, "world", 5));
    assert(out[17] == 11 && !memcmp(out + 21, ".unexpected", 11));
    fail_at = 1;
    assert(snapshot(out, &length) == EIO && length == 0); zero(out);
    fail_at = 99;
    names[1] = "world";
    assert(snapshot(out, &length) == EIO && length == 0); zero(out);
    names[1] = "bad/name";
    assert(snapshot(out, &length) == EIO && length == 0); zero(out);
    names[1] = "..";
    assert(snapshot(out, &length) == EIO && length == 0); zero(out);
    char long_name[257]; memset(long_name, 'a', 256); long_name[256] = 0;
    names[1] = long_name;
    assert(snapshot(out, &length) == EIO && length == 0); zero(out);
    char leaves[17][4];
    for (unsigned i = 0; i < 17; ++i) {
        leaves[i][0] = 'a' + i; leaves[i][1] = 0; names[i] = leaves[i];
    }
    nentries = 17;
    assert(snapshot(out, &length) == ENOSPC && length == 0); zero(out);
    directory_error = ESTALE;
    unsigned before = opened;
    assert(snapshot(out, &length) == ESTALE && length == 0); zero(out);
    assert(opened == before && opened == closed && allocated == freed);
    return 0;
}
