/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual executable-create admission body with a counted storage provider. */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include "zpl-mutate.h"
static unsigned effects;
static int hash_create_mode(aether_zpl_view *view, uint64_t directory,
    uint64_t generation, const unsigned char *name, size_t length,
    uint64_t uid, uint64_t gid, uint64_t seconds, uint64_t nanos,
    aether_zpl_node *created, aether_zpl_write_result *out, uint64_t mode)
{
    (void)view; (void)directory; (void)generation; (void)name; (void)length;
    (void)uid; (void)gid; (void)seconds; (void)nanos;
    ++effects; created->mode = S_IFREG | mode; out->state = 2; out->txg = 1;
    return 0;
}
#include "mawk-create-function.inc"
int main(void)
{
    aether_zpl_node node;
    aether_zpl_write_result out;
#ifdef AETHER_FS_PACKAGE_IMPORT
#if AETHER_PACKAGE_IMPORT_PHASE == 1
    const char *name = "awk"; uint64_t phase = 9;
#else
    const char *name = "toybox"; uint64_t phase = 1;
#endif
#elif defined(AETHER_FS_PACKAGE_QUERY)
#ifdef AETHER_FS_PACKAGE_QUERY_SECOND
    const char *name = "toybox"; uint64_t phase = 1;
#else
    const char *name = "awk"; uint64_t phase = 7;
#endif
#elif defined(AETHER_FS_PACKAGE_MAWK)
    const char *name = "awk"; uint64_t phase = 3;
#else
    const char *name = "dirname"; uint64_t phase = 5;
#endif
    int result = aether_zpl_create_hash_executable(NULL, 2, 1,
        (const unsigned char *)name, strlen(name), 1000, 1000, 1, 0, phase, &node, &out);
#ifdef AETHER_FS_PACKAGE_HASH_COLD
    assert(result == EROFS && !effects && !node.mode && !out.state);
#else
    assert(!result && effects == 1 && node.mode == (S_IFREG | 0700) && out.state == 2);
#endif
    effects = 0;
    for (uint64_t wrong = 0; wrong <= 10; ++wrong) {
        if (wrong == phase) continue;
        assert(aether_zpl_create_hash_executable(NULL, 2, 1,
            (const unsigned char *)name, strlen(name), 1000, 1000, 1, 0, wrong, &node, &out) == EINVAL);
    }
    for (unsigned i = 0; i < 3; ++i) {
        const char *wrong = i == 0 ? "check.sh" : i == 1 ? "state-schema.awk" : "database";
        assert(aether_zpl_create_hash_executable(NULL, 2, 1,
            (const unsigned char *)wrong, strlen(wrong), 1000, 1000, 1, 0, phase, &node, &out) == EINVAL);
    }
    assert(aether_zpl_create_hash_executable(NULL, 2, 1,
        (const unsigned char *)name, strlen(name), 0, 1000, 1, 0, phase, &node, &out) == EINVAL);
    assert(!effects && !node.mode && !out.state);
    return 0;
}
