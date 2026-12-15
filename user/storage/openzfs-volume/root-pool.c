/* SPDX-License-Identifier: BSD-2-Clause */
/* Single-use private installer storage operation. The launch owner supplies
 * the exclusive partition and UTC. Failed or incomplete effects are never
 * retried, repaired or exported as a successful installation. */
#include <sys/dmu.h>
#include <sys/dmu_objset.h>
#include <sys/dsl_prop.h>
#include <sys/spa_impl.h>
#include <sys/vdev_impl.h>
#include <sys/zfeature.h>
#include <sys/stat.h>
#include <time.h>
#include <string.h>
#include "volume.h"
#include "zpl-roots.h"
#include "zpl-mutate.h"
#include "pool-bulk-lifetime.h"
#include "pool-flow-witness.h"
#ifdef AETHER_ROOT_IMPORT_FIXTURE
#if !defined(AETHER_INSTALLED_SERVICE) || defined(AETHER_SETTINGS_FIXTURE)
#error "Root import fixture requires a separate installed test engine"
#endif
#include <sys/zfs_file.h>

/* Only the file vdev in this test image uses this open. Label intake still
 * uses the real provider. OpenZFS may dispatch the vdev open to a worker. */
static int root_open_denied;
int aether_root_unavailable(const char *path, int flags, int mode, cred_t *cr,
                            zfs_file_t **file)
{
    (void)flags;
    (void)cr;
    if (!file)
        return EINVAL;
    *file = NULL;
    if (!path || strcmp(path, AETHER_VOLUME_PATH) || mode)
        return EINVAL;
    __atomic_store_n(&root_open_denied, 1, __ATOMIC_RELEASE);
    return ENODEV;
}
#endif
#if defined(AETHER_SETTINGS_FIXTURE) && !defined(AETHER_INSTALLED_SERVICE)
#error "Settings fixture is restricted to the sealed installed test engine"
#endif
#ifdef AETHER_INSTALLED_SERVICE
#include "home-native.h"
#if !defined(AETHER_ROOT_POOL) || !defined(AETHER_ROOT_GUID) || \
    !defined(AETHER_ROOT_INSTALL) || !defined(AETHER_ROOT_SETTINGS) || \
    !defined(AETHER_FS_DEVELOPMENT) || !defined(AETHER_FS_PACKAGE_IMPORT) || \
    AETHER_PACKAGE_IMPORT_PHASE != 4
#error "Installed service requires the complete selected root and HOME profile"
#endif
#endif

extern int aether_pool_label_read(nvlist_t **);
extern int aether_pool_label_config(nvlist_t *, nvlist_t **);
static int root_consumed;
static const char *const root_names[] = {
    "rpool/ROOT", "rpool/ROOT/default", "rpool/ROOT/home"};
static const char *const root_mounts[] = {"none", "/", "/home"};
#ifndef AETHER_ROOT_INSTALL
static const unsigned char marker_name[] = "aether-install-proof";
static const unsigned char marker_bytes[] = "Aether root pool persists\n";
#endif

static int pool_empty(void)
{
    spa_namespace_enter(FTAG);
    int empty = spa_next(NULL) == NULL;
    spa_namespace_exit(FTAG);
    return empty ? 0 : EBUSY;
}

static int pool_valid(spa_t *spa, int writable, uint64_t expected,
                       uint64_t leaf_expected)
{
    if (!spa || strcmp(spa_name(spa), "rpool") ||
        !!spa_writeable(spa) != writable || !spa_guid(spa) ||
        (expected && spa_guid(spa) != expected) ||
        spa_version(spa) != SPA_VERSION_FEATURES)
        return EXDEV;
    for (spa_feature_t f = 0; f < SPA_FEATURES; ++f)
        if (spa_feature_is_enabled(spa, f))
            return ENOTSUP;
    vdev_t *root = spa->spa_root_vdev;
    if (!root || root->vdev_children != 1)
        return ENOTSUP;
    vdev_t *leaf = root->vdev_child[0];
    if (!leaf || leaf->vdev_children || !leaf->vdev_guid ||
        (leaf_expected && leaf->vdev_guid != leaf_expected) ||
        strcmp(leaf->vdev_ops->vdev_op_type, VDEV_TYPE_FILE) ||
        !leaf->vdev_path || strcmp(leaf->vdev_path, AETHER_VOLUME_PATH) ||
        leaf->vdev_ashift != 9 || leaf->vdev_islog ||
        !leaf->vdev_asize || leaf->vdev_asize > UINT64_C(266338304))
        return ENOTSUP;
    return 0;
}

static int properties(spa_t *spa, int create)
{
    int error;
    if (create) {
        error = dsl_prop_set_string("rpool", "mountpoint", ZPROP_SRC_LOCAL,
                                    "none");
        if (!error)
            error = dsl_prop_set_int("rpool", "canmount", ZPROP_SRC_LOCAL,
                                     ZFS_CANMOUNT_OFF);
        if (error)
            return error;
    }
    for (size_t i = 0; i < 3; ++i) {
        uint64_t wanted = i ? ZFS_CANMOUNT_NOAUTO : ZFS_CANMOUNT_OFF;
        if (create) {
            error = dsl_prop_set_string(root_names[i], "mountpoint",
                                        ZPROP_SRC_LOCAL, root_mounts[i]);
            if (!error)
                error = dsl_prop_set_int(root_names[i], "canmount",
                                         ZPROP_SRC_LOCAL, wanted);
            if (error)
                return error;
        }
        char mount[64] = {0};
        uint64_t canmount = UINT64_MAX;
        error = dsl_prop_get(root_names[i], "mountpoint", 1, sizeof(mount),
                              mount, NULL);
        if (!error)
            error = dsl_prop_get_integer(root_names[i], "canmount", &canmount,
                                          NULL);
        if (error)
            return error;
        if (!memchr(mount, 0, sizeof(mount)) ||
            strcmp(mount, root_mounts[i]) || canmount != wanted)
            return EIO;
    }
    nvlist_t *props = NULL, *boot = NULL;
    error = nvlist_alloc(&props, NV_UNIQUE_NAME, 0);
    if (error)
        return error;
    if (create) {
        error = nvlist_add_string(props, "bootfs", root_names[1]);
        if (!error)
            error = spa_prop_set(spa, props);
        nvlist_free(props);
        props = NULL;
        if (!error)
            error = nvlist_alloc(&props, NV_UNIQUE_NAME, 0);
    }
    if (!error)
        error = spa_prop_get(spa, props);
    const char *name = NULL;
    if (!error)
        error = nvlist_lookup_nvlist(props, "bootfs", &boot);
    if (!error)
        error = nvlist_lookup_string(boot, ZPROP_VALUE, &name);
    if (!error && strcmp(name, root_names[1]))
        error = EIO;
    nvlist_free(props);
    return error;
}

#ifdef AETHER_ROOT_INSTALL
#include "root-install.inc"
#endif

static int verify_files(spa_t *spa)
{
#ifdef AETHER_ROOT_INSTALL
    return verify_install(spa);
#else
    for (size_t i = 0; i < 3; ++i) {
        aether_zpl_view *view = NULL;
        aether_zpl_node root, file;
        int error = spa_writeable(spa)
            ? aether_zpl_open_write(spa, root_names[i], &view)
            : aether_zpl_open(spa, root_names[i], &view);
        if (!error)
            error = aether_zpl_root(view, &root);
        if (!error && (root.mode != (S_IFDIR | 0755) ||
                       root.size != (i == 1 ? 3 : 2)))
            error = EIO;
        if (!error && i == 1) {
            error = aether_zpl_lookup(view, root.object, root.generation,
                                      marker_name, sizeof(marker_name) - 1,
                                      &file);
            if (!error && (file.mode != (S_IFREG | 0600) ||
                           file.size != sizeof(marker_bytes) - 1))
                error = EIO;
            unsigned char bytes[sizeof(marker_bytes)] = {0};
            size_t count = 0;
            if (!error)
                error = aether_zpl_read(view, file.object, file.generation, 0,
                                        bytes, sizeof(marker_bytes) - 1, &count);
            if (!error && (count != sizeof(marker_bytes) - 1 ||
                           memcmp(bytes, marker_bytes, count)))
                error = EIO;
        }
        aether_zpl_close(&view);
        if (error)
            return error;
    }
    return 0;
#endif
}

#ifndef AETHER_ROOT_GUID
static int create_pool(void)
{
    nvlist_t *root = NULL, *leaf = NULL, *props = NULL;
    int error;
#define CREATE_STEP(op) do { if ((error = (op))) goto done; } while (0)
    CREATE_STEP(nvlist_alloc(&root, NV_UNIQUE_NAME, 0));
    CREATE_STEP(nvlist_alloc(&leaf, NV_UNIQUE_NAME, 0));
    CREATE_STEP(nvlist_alloc(&props, NV_UNIQUE_NAME, 0));
    CREATE_STEP(nvlist_add_string(root, ZPOOL_CONFIG_TYPE, VDEV_TYPE_ROOT));
    CREATE_STEP(nvlist_add_string(leaf, ZPOOL_CONFIG_TYPE, VDEV_TYPE_FILE));
    CREATE_STEP(nvlist_add_string(leaf, ZPOOL_CONFIG_PATH, AETHER_VOLUME_PATH));
    CREATE_STEP(nvlist_add_uint64(leaf, ZPOOL_CONFIG_ASHIFT, 9));
    const nvlist_t *children[] = {leaf};
    CREATE_STEP(nvlist_add_nvlist_array(root, ZPOOL_CONFIG_CHILDREN, children, 1));
    CREATE_STEP(nvlist_add_string(props, "cachefile", "none"));
    CREATE_STEP(nvlist_add_uint64(props, "multihost", 0));
    CREATE_STEP(nvlist_add_uint64(props, "autotrim", 0));
    CREATE_STEP(nvlist_add_uint64(props, "autoexpand", 0));
    /* Original spa_create defaults to format 5000 without feature properties. */
    CREATE_STEP(spa_create("rpool", root, props, NULL, NULL));
done:
    nvlist_free(props);
    nvlist_free(leaf);
    nvlist_free(root);
#undef CREATE_STEP
    return error;
}

#ifndef AETHER_ROOT_INSTALL
static int create_file(spa_t *spa, const struct timespec *now)
{
    aether_zpl_view *view = NULL;
    aether_zpl_node root, file;
    aether_zpl_write_result result = {0};
    int error = aether_zpl_open_write(spa, root_names[1], &view);
    if (!error)
        error = aether_zpl_root(view, &root);
    if (!error)
        error = aether_zpl_create(view, root.object, root.generation,
                                  marker_name, sizeof(marker_name) - 1, 0, 0,
                                  now->tv_sec, now->tv_nsec, &file, &result);
    if (!error) {
        aether_zpl_node observed;
        error = aether_zpl_lookup(view, root.object, root.generation,
                                  marker_name, sizeof(marker_name) - 1,
                                  &observed);
        if (!error && (observed.object != file.object ||
                       observed.generation != file.generation ||
                       observed.mode != (S_IFREG | 0600) || observed.size))
            error = EIO;
    }
    aether_zpl_close(&view);
    dmu_buf_user_evict_wait();
    if (error)
        return error;
    error = aether_pool_namespace0_retire(0, result.txg, result.bytes_staged,
                                          result.state);
    if (error)
        return error;
    error = aether_zpl_open_write(spa, root_names[1], &view);
    if (!error)
        error = aether_zpl_write(view, file.object, file.generation, 0,
                                 marker_bytes, sizeof(marker_bytes) - 1,
                                 now->tv_sec, now->tv_nsec, &result);
    if (!error) {
        unsigned char bytes[sizeof(marker_bytes)] = {0};
        size_t count = 0;
        error = aether_zpl_read(view, file.object, file.generation, 0, bytes,
                                sizeof(marker_bytes) - 1, &count);
        if (!error && (count != sizeof(marker_bytes) - 1 ||
                       memcmp(bytes, marker_bytes, count)))
            error = EIO;
    }
    aether_zpl_close(&view);
    dmu_buf_user_evict_wait();
    if (!error)
        error = aether_pool_service_bytes_retire(0, result.txg,
                     result.bytes_staged, result.state, sizeof(marker_bytes) - 1);
    return error;
}
#endif
#else
#if !defined(AETHER_ROOT_LEAF) || AETHER_ROOT_GUID == 0 || AETHER_ROOT_LEAF == 0
#error "Cold root import requires both recorded nonzero GUIDs"
#endif
static int import_pool(void)
{
    nvlist_t *label = NULL, *config = NULL, *props = NULL;
    int error = aether_pool_label_read(&label);
    if (!error)
        error = aether_pool_label_config(label, &config);
    if (!error)
        error = nvlist_alloc(&props, NV_UNIQUE_NAME, 0);
    if (!error)
        error = nvlist_add_string(props, "cachefile", "none");
#ifndef AETHER_INSTALLED_SERVICE
    if (!error)
        error = nvlist_add_uint64(props, "readonly", 1);
#endif
#ifdef AETHER_ROOT_IMPORT_FIXTURE
    __atomic_store_n(&root_open_denied, 0, __ATOMIC_RELEASE);
#endif
    if (!error)
        error = spa_import("rpool", config, props, 0);
#ifdef AETHER_ROOT_IMPORT_FIXTURE
    /* Never reach service startup, including on unexpected import success. */
    error = error && __atomic_load_n(&root_open_denied, __ATOMIC_ACQUIRE) ? 204 : 203;
#endif
    nvlist_free(props);
    nvlist_free(config);
    nvlist_free(label);
    return error;
}
#endif

#ifdef AETHER_INSTALLED_SERVICE
/* The engine owns its partition grant and initialized result. The service can
 * borrow the writable SPA only after its immutable installation is verified.
 * A failed service keeps the SPA for the failed-engine stop and reconciliation.
 */
int aether_fs_home_engine_import(struct aether_fs_home_launch_state *out)
{
    if (!out || out->version != 1 || out->bytes != sizeof(*out))
        return EINVAL;
    if (root_consumed)
        return EALREADY;
    root_consumed = 1;
    int error = pool_empty();
#ifdef AETHER_ROOT_IMPORT_FIXTURE
    if (error)
        return 203;
#endif
    if (!error)
        error = import_pool();
    if (error)
#ifdef AETHER_SETTINGS_FIXTURE
        return 203;
#else
        return error;
#endif
    spa_t *spa = NULL;
    error = spa_open("rpool", &spa, FTAG);
    if (error)
#ifdef AETHER_SETTINGS_FIXTURE
        return 203;
#else
        return error;
#endif
    out->phases |= AETHER_FS_IMPORT;
    error = pool_valid(spa, 1, AETHER_ROOT_GUID, AETHER_ROOT_LEAF);
    if (!error)
        error = properties(spa, 0);
    if (!error)
        error = verify_files(spa);
#ifdef AETHER_SETTINGS_FIXTURE
    if (!error)
        error = settings_fixture(spa);
    else
        error = 203;
#endif
    int service_error = 0, protocol = 0, ordered_required = 0;
    if (!error) {
        out->phases |= AETHER_FS_SERVICE;
        service_error = aether_fs_home_launch_serve(spa, out);
        ordered_required = aether_fs_home_order_required(&out->home, &protocol);
        if (protocol)
            service_error = EPROTO;
    }
    if (service_error)
        return service_error;
    spa_close(spa, FTAG);
    out->phases |= AETHER_FS_SPA_CLOSED;
    if (error)
        return error;
    dmu_buf_user_evict_wait();
    nvlist_t *exported = NULL;
    error = spa_export("rpool", &exported, B_FALSE, B_FALSE);
    nvlist_free(exported);
    if (error)
        return error;
    int remaining = pool_empty();
    unsigned order_error = ordered_required ? aether_pool_hooks_check_ordered() : 0;
    if (remaining || order_error)
        return EIO;
    out->phases |= AETHER_FS_EXPORTED;
    return 0;
}
#else
int aether_root_pool(uint64_t *pool_guid, uint64_t *leaf_guid)
{
    if (!pool_guid || !leaf_guid || pool_guid == leaf_guid)
        return EINVAL;
    *pool_guid = *leaf_guid = 0;
    if (root_consumed)
        return EALREADY;
    root_consumed = 1;
    int error = pool_empty();
    if (error)
        return error;
#ifdef AETHER_ROOT_GUID
    error = import_pool();
#else
    error = create_pool();
#endif
    if (error)
        return error;
    spa_t *spa = NULL;
    error = spa_open("rpool", &spa, FTAG);
    if (error)
        return error;
#ifdef AETHER_ROOT_GUID
    error = pool_valid(spa, 0, AETHER_ROOT_GUID, AETHER_ROOT_LEAF);
#else
    error = pool_valid(spa, 1, 0, 0);
#endif
    uint64_t guid = spa_guid(spa), leaf = 0;
    if (!error)
        leaf = spa->spa_root_vdev->vdev_child[0]->vdev_guid;
#ifndef AETHER_ROOT_GUID
    struct timespec now;
    if (!error && clock_gettime(CLOCK_REALTIME, &now))
        error = errno;
    if (!error && (now.tv_sec < 0 || now.tv_nsec < 0 ||
                   now.tv_nsec >= 1000000000))
        error = EINVAL;
    aether_zpl_roots roots = {0};
    if (!error)
        error = aether_zpl_initialize_roots(spa, guid, now.tv_sec, now.tv_nsec,
                                            &roots);
    if (!error && (roots.attempted != 3 || roots.verified != 3))
        error = EIO;
    if (!error)
        error = properties(spa, 1);
    if (!error)
#ifdef AETHER_ROOT_INSTALL
        error = create_install(spa, &now);
#else
        error = create_file(spa, &now);
#endif
#else
    if (!error)
        error = properties(spa, 0);
#endif
    if (!error)
        error = verify_files(spa);
    spa_close(spa, FTAG);
    dmu_buf_user_evict_wait();
    if (error)
        return error; /* Keep uncertain/partial state retired for inspection. */
#ifdef AETHER_ROOT_GUID
    spa_namespace_enter(FTAG);
    spa = spa_lookup("rpool");
    int safe = spa && !spa_writeable(spa) && spa_refcount_zero(spa) &&
               spa_next(NULL) == spa && spa_next(spa) == NULL;
    spa_namespace_exit(FTAG);
    if (!safe)
        return EBUSY;
    spa_evict_all();
#else
    if (aether_pool_hooks_check_ordered())
        return EIO;
    nvlist_t *exported = NULL;
    error = spa_export("rpool", &exported, B_FALSE, B_FALSE);
    nvlist_free(exported);
    if (error)
        return error;
    if (aether_pool_hooks_check_ordered())
        return EIO;
    nvlist_t *label = NULL, *config = NULL;
    error = aether_pool_label_read(&label);
    if (!error)
        error = aether_pool_label_config(label, &config);
    uint64_t recorded = 0, recorded_leaf = 0;
    if (!error)
        error = nvlist_lookup_uint64(label, ZPOOL_CONFIG_POOL_GUID, &recorded);
    if (!error)
        error = nvlist_lookup_uint64(label, ZPOOL_CONFIG_GUID, &recorded_leaf);
    if (!error && (recorded != guid || recorded_leaf != leaf))
        error = EIO;
    nvlist_free(config);
    nvlist_free(label);
    if (error)
        return error;
#endif
    error = pool_empty();
    if (error)
        return error;
    *pool_guid = guid;
    *leaf_guid = leaf;
    return 0;
}
#endif
