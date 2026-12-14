/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual initializer/provider over API doubles. No disk encoding or I/O. */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "zpl-roots.h"

#define CHECK(c)                                                               \
    do {                                                                       \
        if (!(c)) {                                                            \
            fprintf(stderr, "HOST ZPL ROOTS oracle95 line%d\n", __LINE__);     \
            exit(95);                                                          \
        }                                                                      \
    } while (0)

enum {
    B_FALSE,
    B_TRUE,
    KM_NOSLEEP = 17,
    DMU_OST_ZFS = 2,
    DMU_OT_NONE = 0,
    DMU_OT_MASTER_NODE = 21,
    DMU_OT_SA_MASTER_NODE = 22,
    DMU_OT_SA = 23,
    DMU_OT_DIRECTORY_CONTENTS = 24,
    DMU_OT_PLAIN_FILE_CONTENTS = 25,
    DMU_OT_UNLINKED_SET = 26,
    SA_HDL_PRIVATE = 2,
    MASTER_NODE_OBJ = 1,
    ZPL_VERSION_SA = 5,
    ZFS_CASE_SENSITIVE = 0,
    SPA_VERSION_FEATURES = 5000,
    SPA_FEATURES = 3,
    ZFS_PROP_NORMALIZE = 10,
    ZFS_PROP_CASE = 11,
    ZFS_PROP_UTF8ONLY = 12,
    ZPL_MODE,
    ZPL_SIZE,
    ZPL_GEN,
    ZPL_UID,
    ZPL_GID,
    ZPL_PARENT,
    ZPL_FLAGS,
    ZPL_ATIME,
    ZPL_MTIME,
    ZPL_CTIME,
    ZPL_CRTIME,
    ZPL_LINKS,
    ZPL_DACL_COUNT,
    ZPL_DACL_ACES,
    ZPL_PROJID,
    ZPL_END
};
#define ZPL_VERSION_STR "VERSION"
#define ZFS_SA_ATTRS "SA_ATTRS"
#define ZFS_UNLINKED_SET "DELETE_QUEUE"
#define ZFS_ROOT_OBJ "ROOT"
#define DNODE_MIN_SIZE 512
#define DN_BONUS_SIZE(n) ((n) - 192)
#define ZFS_XATTR 1
#define ZFS_ARCHIVE 2
#define ZFS_AV_MODIFIED 4
#define ZFS_ACL_TRIVIAL 8
#define ZFS_ACL_PROTECTED 16
#define ZFS_PROJID 32
#define ACE_ACCESS_ALLOWED_ACE_TYPE 0
#define ACE_OWNER 1
#define ACE_GROUP 2
#define ACE_IDENTIFIER_GROUP 4
#define ACE_EVERYONE 8
#define ACE_READ_DATA (1U << 0)
#define ACE_WRITE_DATA (1U << 1)
#define ACE_APPEND_DATA (1U << 2)
#define ACE_EXECUTE (1U << 3)
#define ACE_DELETE_CHILD (1U << 4)
#define ACE_READ_ATTRIBUTES (1U << 5)
#define ACE_WRITE_ATTRIBUTES (1U << 6)
#define ACE_READ_NAMED_ATTRS (1U << 7)
#define ACE_WRITE_NAMED_ATTRS (1U << 8)
#define ACE_READ_ACL (1U << 9)
#define ACE_WRITE_ACL (1U << 10)
#define ACE_WRITE_OWNER (1U << 11)
#define ACE_SYNCHRONIZE (1U << 12)

typedef int boolean_t;
typedef int spa_feature_t;
typedef int sa_attr_type_t;
typedef int sa_attr_reg_t;
typedef int cred_t;
typedef struct {
    int unused;
} dsl_crypto_params_t;
typedef struct spa {
    uint64_t guid, version;
    const char *name;
    int writable, feature;
} spa_t;
typedef struct {
    int doi_type, doi_bonus_type;
} dmu_object_info_t;
typedef struct {
    int type, bonus, attributes;
    uint64_t mode, size, gen, uid, gid, parent, flags, links;
} inode_t;
typedef struct objset {
    int os_encrypted, existing, accounting, complete, mapped;
    uint64_t next, version, sa, unlinked, root;
    inode_t nodes[8];
    sa_attr_type_t mapping[ZPL_END];
} objset_t;
typedef struct {
    uint64_t txg;
} dmu_tx_t;
typedef struct {
    objset_t *os;
    uint64_t object;
} sa_handle_t;
typedef struct {
    int attr;
    void *value;
    size_t bytes;
} sa_bulk_attr_t;
typedef struct {
    uint16_t z_type, z_flags;
    uint32_t z_access_mask;
} zfs_ace_hdr_t;
#define SA_ADD_BULK_ATTR(a, n, id, locator, data, length)                      \
    ((a)[(n)++] = (sa_bulk_attr_t){id, data, length})
static const sa_attr_reg_t zfs_attr_table[ZPL_END] = {0};
static const char *const names[] = {"rpool/ROOT", "rpool/ROOT/default",
                                    "rpool/ROOT/home"};
static spa_t pool, other;
static objset_t datasets[3], *current;
static dmu_tx_t tx;
static sa_handle_t handle;
static const void *owner;
static int calls, fault, allocated, owned, handles, creating, attempts;
static int mode, callback_calls;
static uint64_t seconds = 123, nanos = 456;

static int fail(void) { return ++calls == fault ? EIO : 0; }
static int spa_writeable(spa_t *p) { return p->writable; }
static char *spa_name(spa_t *p) { return (char *)p->name; }
static uint64_t spa_guid(spa_t *p) { return p->guid; }
static uint64_t spa_version(spa_t *p) { return p->version; }
static int spa_feature_is_enabled(spa_t *p, spa_feature_t feature)
{
    CHECK(feature >= 0 && feature < SPA_FEATURES);
    return p->feature == feature;
}
static void *kmem_zalloc(size_t n, int flags)
{
    CHECK(flags == KM_NOSLEEP && !allocated);
    if (fail())
        return NULL;
    ++allocated;
    return calloc(1, n);
}
static void kmem_free(void *p, size_t n)
{
    CHECK(p && n && allocated == 1 && !owned && !handles);
    --allocated;
    free(p);
}
static int dmu_objset_own(const char *name, int type, int ro, int decrypt,
                          const void *tag, objset_t **out)
{
    CHECK(!creating && !owned && type == DMU_OST_ZFS && !decrypt && tag);
    CHECK(ro == B_TRUE || ro == B_FALSE);
    int index;
    for (index = 0; index < 3 && strcmp(name, names[index]); ++index) {
    }
    CHECK(index < 3 && datasets[index].existing);
    current = &datasets[index];
    *out = current;
    int error = fail();
    if (!error) {
        owned = 1;
        owner = tag;
    }
    return error;
}
static void dmu_objset_disown(objset_t *os, int decrypt, const void *tag)
{
    CHECK(os == current && owned && !decrypt && owner == tag && !handles);
    owned = 0;
}
static spa_t *dmu_objset_spa(objset_t *os)
{
    CHECK(os == current && (creating || owned));
    return mode == 16 ? &other : &pool;
}
static int dmu_objset_is_snapshot(objset_t *os)
{
    CHECK(os == current && owned);
    return 0;
}
static int dmu_objset_userused_enabled(objset_t *os)
{
    CHECK(os == current && (creating || owned));
    return os->accounting;
}
static int dmu_objset_userspace_present(objset_t *os)
{
    CHECK(os == current && (creating || owned));
    return os->complete;
}
static int dmu_objset_userobjspace_upgradable(objset_t *os)
{
    CHECK(os == current && owned);
    return 0;
}
static int dmu_objset_projectquota_upgradable(objset_t *os)
{
    CHECK(os == current && owned);
    return 0;
}
static uint64_t dmu_tx_get_txg(dmu_tx_t *p)
{
    CHECK(p == &tx && creating);
    return mode == 17 ? 0 : p->txg;
}
static int dmu_object_info(objset_t *os, uint64_t object,
                           dmu_object_info_t *out)
{
    CHECK(os == current && owned);
    int error = fail();
    if (error)
        return error;
    if (object >= 8 || !os->nodes[object].type)
        return ENOENT;
    *out = (dmu_object_info_t){os->nodes[object].type, os->nodes[object].bonus};
    return 0;
}
static int zap_create_claim(objset_t *os, uint64_t object, int type, int bonus,
                            int bytes, dmu_tx_t *p)
{
    CHECK(os == current && creating && p == &tx && object == 1);
    CHECK(type == DMU_OT_MASTER_NODE && bonus == DMU_OT_NONE && !bytes);
    int error = fail();
    if (!error)
        os->nodes[object].type = type;
    return error;
}
static uint64_t zap_create(objset_t *os, int type, int bonus, int bytes,
                           dmu_tx_t *p)
{
    CHECK(os == current && creating && p == &tx);
    CHECK(type == DMU_OT_SA_MASTER_NODE || type == DMU_OT_UNLINKED_SET ||
          type == DMU_OT_DIRECTORY_CONTENTS);
    if (type == DMU_OT_DIRECTORY_CONTENTS)
        CHECK(bonus == DMU_OT_SA && bytes == DN_BONUS_SIZE(DNODE_MIN_SIZE));
    else
        CHECK(bonus == DMU_OT_NONE && !bytes);
    if (fail())
        return 0;
    CHECK(os->next < 8);
    uint64_t id = os->next++;
    os->nodes[id] = (inode_t){.type = type, .bonus = bonus};
    return id;
}
static int zap_add(objset_t *os, uint64_t object, const char *name, int width,
                   int count, const uint64_t *value, dmu_tx_t *p)
{
    CHECK(os == current && creating && p == &tx && object == 1);
    CHECK(width == 8 && count == 1 && value);
    int error = fail();
    if (error)
        return error;
    if (!strcmp(name, ZPL_VERSION_STR))
        os->version = *value;
    else if (!strcmp(name, ZFS_SA_ATTRS))
        os->sa = *value;
    else if (!strcmp(name, ZFS_UNLINKED_SET))
        os->unlinked = *value;
    else if (!strcmp(name, ZFS_ROOT_OBJ))
        os->root = *value;
    else
        CHECK(0);
    return 0;
}
static int zap_lookup(objset_t *os, uint64_t object, const char *name,
                      int width, int count, uint64_t *value)
{
    CHECK(os == current && owned && object == 1 && width == 8 && count == 1);
    int error = fail();
    if (error)
        return error;
    if (!strcmp(name, ZPL_VERSION_STR))
        *value = os->version;
    else if (!strcmp(name, ZFS_SA_ATTRS))
        *value = os->sa;
    else {
        CHECK(!strcmp(name, ZFS_ROOT_OBJ));
        *value = os->root;
    }
    return *value ? 0 : ENOENT;
}
static int zfs_get_zplprop(objset_t *os, int property, uint64_t *value)
{
    CHECK(os == current && owned && property >= ZFS_PROP_NORMALIZE &&
          property <= ZFS_PROP_UTF8ONLY);
    int error = fail();
    if (!error)
        *value = 0;
    return error;
}
static int dsl_prop_get_integer(const char *name, const char *property,
                                uint64_t *value, char *setpoint)
{
    CHECK(current && !strcmp(name, names[current - datasets]) && owned);
    CHECK(!strcmp(property, "readonly") && !setpoint);
    int error = fail();
    if (!error)
        *value = 0;
    return error;
}
static int sa_setup(objset_t *os, uint64_t object, const sa_attr_reg_t *table,
                    int count, sa_attr_type_t **out)
{
    CHECK(os == current && (creating || owned) && object == os->sa);
    CHECK(object && table == zfs_attr_table && count == ZPL_END);
    int error = fail();
    if (error)
        return error;
    for (int i = 0; i < ZPL_END; ++i)
        os->mapping[i] = i * 7 + 19;
    os->mapped = 1;
    *out = os->mapping;
    return 0;
}
static int sa_handle_get(objset_t *os, uint64_t object, void *user, int kind,
                         sa_handle_t **out)
{
    CHECK(os == current && (creating || owned) && !handles && !user);
    CHECK(kind == SA_HDL_PRIVATE && object < 8 && os->mapped);
    int error = fail();
    if (error)
        return error;
    handles = 1;
    handle = (sa_handle_t){os, object};
    *out = &handle;
    return 0;
}
static void sa_handle_destroy(sa_handle_t *p)
{
    CHECK(p == &handle && handles == 1);
    handles = 0;
}
static int sa_bulk_lookup(sa_handle_t *p, sa_bulk_attr_t *attrs, int count)
{
    CHECK(p == &handle && handles && owned && count == 6);
    int error = fail();
    if (error)
        return error;
    inode_t *node = &p->os->nodes[p->object];
    CHECK(node->attributes);
    for (int i = 0; i < count; ++i) {
        CHECK(attrs[i].bytes == 8);
        uint64_t v = 0;
        int id = (attrs[i].attr - 19) / 7;
        if (id == ZPL_MODE)
            v = node->mode;
        else if (id == ZPL_SIZE)
            v = node->size;
        else if (id == ZPL_GEN)
            v = node->gen;
        else if (id == ZPL_LINKS)
            v = node->links;
        else if (id == ZPL_PARENT)
            v = node->parent;
        else {
            CHECK(id == ZPL_FLAGS);
            v = node->flags;
        }
        memcpy(attrs[i].value, &v, 8);
    }
    return 0;
}
static int sa_replace_all_by_template(sa_handle_t *p, sa_bulk_attr_t *attrs,
                                      int count, dmu_tx_t *transaction)
{
    CHECK(p == &handle && handles && creating && transaction == &tx);
    CHECK(count == 14);
    int error = fail();
    if (error)
        return error;
    inode_t *node = &p->os->nodes[p->object];
    int seen[ZPL_END] = {0};
    const int leading[] = {ZPL_MODE, ZPL_SIZE,   ZPL_GEN,  ZPL_UID,
                           ZPL_GID,  ZPL_PARENT, ZPL_FLAGS};
    for (int i = 0; i < count; ++i) {
        int id = (attrs[i].attr - 19) / 7;
        CHECK(id >= 0 && id < ZPL_END && !seen[id]++);
        if (i < 7)
            CHECK(id == leading[i]);
        if (id >= ZPL_ATIME && id <= ZPL_CRTIME) {
            CHECK(attrs[i].bytes == 16);
            uint64_t *time = attrs[i].value;
            CHECK(time[0] == seconds && time[1] == nanos);
            continue;
        }
        if (id == ZPL_DACL_ACES) {
            CHECK(attrs[i].bytes == 3 * sizeof(zfs_ace_hdr_t));
            const zfs_ace_hdr_t *acl = attrs[i].value;
            CHECK(acl[0].z_type == ACE_ACCESS_ALLOWED_ACE_TYPE &&
                  acl[0].z_flags == ACE_OWNER);
            CHECK(acl[1].z_type == ACE_ACCESS_ALLOWED_ACE_TYPE &&
                  acl[1].z_flags == (ACE_GROUP | ACE_IDENTIFIER_GROUP));
            CHECK(acl[2].z_type == ACE_ACCESS_ALLOWED_ACE_TYPE &&
                  acl[2].z_flags == ACE_EVERYONE);
            uint32_t common = ACE_READ_ATTRIBUTES | ACE_READ_NAMED_ATTRS |
                              ACE_READ_ACL | ACE_SYNCHRONIZE;
            CHECK(acl[0].z_access_mask ==
                  (common | ACE_READ_DATA | ACE_WRITE_DATA | ACE_APPEND_DATA |
                   ACE_EXECUTE | ACE_DELETE_CHILD | ACE_WRITE_ATTRIBUTES |
                   ACE_WRITE_NAMED_ATTRS | ACE_WRITE_ACL | ACE_WRITE_OWNER));
            CHECK(acl[1].z_access_mask ==
                  (common | ACE_READ_DATA | ACE_EXECUTE));
            CHECK(acl[2].z_access_mask == acl[1].z_access_mask);
            continue;
        }
        CHECK(attrs[i].bytes == 8);
        uint64_t v = *(uint64_t *)attrs[i].value;
        if (id == ZPL_MODE)
            node->mode = v;
        else if (id == ZPL_SIZE)
            node->size = v;
        else if (id == ZPL_GEN)
            node->gen = v;
        else if (id == ZPL_UID)
            node->uid = v;
        else if (id == ZPL_GID)
            node->gid = v;
        else if (id == ZPL_PARENT)
            node->parent = v;
        else if (id == ZPL_FLAGS)
            node->flags = v;
        else if (id == ZPL_LINKS)
            node->links = v;
        else {
            CHECK(id == ZPL_DACL_COUNT && v == 3);
        }
    }
    CHECK(!seen[ZPL_PROJID]);
    CHECK(node->mode == (S_IFDIR | 0755) && node->size == 2 &&
          node->links == 2 && node->gen == tx.txg && !node->uid && !node->gid);
    CHECK(node->parent == p->object &&
          node->flags == (ZFS_ARCHIVE | ZFS_AV_MODIFIED | ZFS_ACL_TRIVIAL |
                          ZFS_ACL_PROTECTED));
    node->attributes = 1;
    return 0;
}
static int dmu_objset_create(
    const char *name, int type, uint64_t flags, dsl_crypto_params_t *crypto,
    void (*callback)(objset_t *, void *, cred_t *, dmu_tx_t *), void *arg)
{
    CHECK(attempts < 3 && !strcmp(name, names[attempts]) &&
          type == DMU_OST_ZFS && !flags && !crypto && callback && arg);
    current = &datasets[attempts++];
    int error = fail();
    if (error)
        return error;
    if (mode == 8)
        return ENOSPC;
    if (current->existing)
        return EEXIST;
    current->existing = 1;
    current->next = 2;
    current->accounting = mode != 10;
    current->complete = mode != 11;
    current->os_encrypted = mode == 12;
    creating = 1;
    tx.txg = 31 + attempts;
    if (mode != 9) {
        ++callback_calls;
        callback(current, arg, NULL, &tx);
    }
    CHECK(!handles && !owned);
    creating = 0;
    if (mode == 13)
        current->version = 4;
    if (mode == 14)
        current->nodes[current->root].parent = 7;
    if (mode == 15)
        current->nodes[current->root].size = 3;
    return 0;
}

#include "provider.inc"
#include "roots.inc"

static void setup(int selected_mode, int selected_fault)
{
    memset(datasets, 0, sizeof(datasets));
    pool = (spa_t){1234, SPA_VERSION_FEATURES, "rpool", 1, -1};
    calls = allocated = owned = handles = creating = attempts = 0;
    callback_calls = 0;
    current = NULL;
    mode = selected_mode;
    fault = selected_fault;
    if (mode == 1)
        pool.writable = 0;
    if (mode == 2)
        pool.name = "other";
    if (mode == 3)
        pool.guid = 4567;
    if (mode == 4)
        pool.version = 28;
    if (mode == 5)
        pool.feature = 1;
    if (mode == 7)
        datasets[0].existing = 1;
}
static int exercise(int selected_mode, int selected_fault)
{
    setup(selected_mode, selected_fault);
    aether_zpl_roots result = {99, 99};
    int error = aether_zpl_initialize_roots(mode == 6 ? NULL : &pool, 1234,
                                            seconds, nanos, &result);
    CHECK(!allocated && !owned && !handles && !creating);
    CHECK(result.attempted == (uint64_t)attempts &&
          result.verified <= result.attempted && result.attempted <= 3);
    if (!selected_mode && !selected_fault) {
        CHECK(!error && result.attempted == 3 && result.verified == 3 &&
              callback_calls == 3);
        for (int i = 0; i < 3; ++i) {
            CHECK(datasets[i].root == 4 && datasets[i].sa == 2 &&
                  datasets[i].unlinked == 3 && datasets[i].version == 5);
        }
    } else {
        CHECK(error && result.verified < 3);
        if (selected_mode >= 1 && selected_mode <= 6)
            CHECK(!attempts && !callback_calls && !result.verified);
        if (selected_mode == 7 || selected_mode == 8)
            CHECK(attempts == 1 && !callback_calls && !result.verified);
        if (selected_mode == 7)
            CHECK(error == EEXIST);
        if (selected_mode == 8)
            CHECK(error == ENOSPC);
        if (selected_mode >= 7 || selected_fault)
            CHECK(result.attempted == result.verified + 1);
        if (selected_fault)
            CHECK(selected_fault == calls);
    }
    return calls;
}
int main(void)
{
    int total = exercise(0, 0);
    for (int at = 1; at <= total; ++at)
        exercise(0, at);
    for (int selected = 1; selected <= 17; ++selected)
        exercise(selected, 0);
    setup(0, 0);
    aether_zpl_roots result;
    CHECK(aether_zpl_initialize_roots(&pool, 0, seconds, nanos, &result));
    CHECK(!attempts && !result.attempted && !result.verified);
    CHECK(aether_zpl_initialize_roots(&pool, 1234, UINT64_MAX, nanos, &result));
    CHECK(!attempts && !result.attempted && !result.verified);
    CHECK(
        aether_zpl_initialize_roots(&pool, 1234, seconds, 1000000000, &result));
    CHECK(!attempts && !result.attempted && !result.verified);
    CHECK(aether_zpl_initialize_roots(&pool, 1234, seconds, nanos, NULL));
    CHECK(!attempts && !allocated && !owned && !handles);
    printf("Passed fresh roots, provider checks, %d API failure points and 17 "
           "denials\n",
           total);
    return 0;
}
