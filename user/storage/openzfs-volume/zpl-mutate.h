/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_ZPL_MUTATE_H
#define AETHER_ZPL_MUTATE_H
#include "zpl-write.h"
#if defined(AETHER_FS_PACKAGE_IMPORT) && !defined(AETHER_FS_PACKAGE_QUERY)
#error "Import publication requires the closed package query provider"
#endif

/* Private serialized engine-owner FFI, not client authority/POSIX policy.
 * Compile zpl-mutate.c instead of zpl-write.c/read.c. All write-header SPA,
 * pointer/alias, accounting, property/teardown and irreversible-error rules
 * apply. Components are 1..255 bytes, not NUL/slash/dot/dotdot. Local IDs
 * <=INT32_MAX are labels only. Create makes a private0600 empty regular SA file
 * with a trivial protected ACL; inherited ACL/project, FUID/special directory
 * modes are unsupported. Rename is same-directory, no replace, single-link
 * regular; identical names are a validated UNASSIGNED no-op. Remove requires no
 * live aliases, no external xattr object and physical extent <=1MiB. No open
 * unlink. Parent/child expected identities are mandatory. bytes_staged stays0,
 * never proof of no effects. Assigned errors commit: retire/stop/investigate,
 * never export/reuse/replay or claim failure atomicity. Created node on error
 * is only an allocation record, not a usable handle. SYNCED is not a public
 * durability acknowledgment. Results/created are initialized and must not alias
 * inputs.
 */
int aether_zpl_create(aether_zpl_view *, uint64_t directory,
                      uint64_t directory_generation, const unsigned char *,
                      size_t length, uint64_t uid, uint64_t gid,
                      uint64_t seconds, uint64_t nanoseconds,
                      aether_zpl_node *created, aether_zpl_write_result *);
#ifdef AETHER_FS_PACKAGE_HASH
/* Closed hash seed: phases5/6 and exact tool names; flat mawk uses phase3/awk. One counted original
 * create installs0700 and matching protected owner-EXECUTE ACL atomically. */
int aether_zpl_create_hash_executable(aether_zpl_view *, uint64_t, uint64_t,
                      const unsigned char *, size_t, uint64_t, uint64_t,
                      uint64_t, uint64_t, uint64_t phase,
                      aether_zpl_node *, aether_zpl_write_result *);
#endif
int aether_zpl_rename(aether_zpl_view *, uint64_t directory,
                      uint64_t directory_generation, const unsigned char *from,
                      size_t from_length, const unsigned char *to,
                      size_t to_length, uint64_t object, uint64_t generation,
                      uint64_t seconds, uint64_t nanoseconds,
                      aether_zpl_write_result *);
int aether_zpl_remove(aether_zpl_view *, uint64_t directory,
                      uint64_t directory_generation, const unsigned char *,
                      size_t length, uint64_t object, uint64_t generation,
                      uint64_t seconds, uint64_t nanoseconds,
                      aether_zpl_write_result *);
#ifdef AETHER_FS_PACKAGE_IMPORT
/* Trusted held identities and serialized single-writer import only. The Owner
 * checks root containment, invocation ownership, phase and live aliases.
 * Mode supports regular0600/0644/0700/0755 or directory0700. Only the
 * AETHER_RESCUE_DIRS build also admits directory0755. Require an exact
 * protected trivial ACL and1000 uid/gid. No-op validates before returning
 * UNASSIGNED. Rename is no-replace, expected regular(single-link) or directory,
 * within one dataset. Cross-parent directory moves update parent links and the
 * child's parent in the same assigned transaction, and reject ancestor cycles.
 * A parent chain over128 non-root components fails; admitted paths are<=255B.
 * No installed-payload deletion, cross-dataset move, overwrite or rollback.
 * Every assigned failure commits and leaves COMMITTED/unknown partial progress;
 * the caller must permanently retire, never export/replay or run cleanup on it.
 * Existing UTC/alias/result-layout and independent durability obligations apply.
 */
int aether_zpl_import_mode(aether_zpl_view *, uint64_t object,
                           uint64_t generation, uint64_t permissions,
                           uint64_t seconds, uint64_t nanoseconds,
                           aether_zpl_write_result *);
int aether_zpl_import_rename(aether_zpl_view *, uint64_t from_directory,
    uint64_t from_generation, const unsigned char *from, size_t from_length,
    uint64_t to_directory, uint64_t to_generation, const unsigned char *to,
    size_t to_length, uint64_t object, uint64_t generation, int directory,
    uint64_t seconds, uint64_t nanoseconds, aether_zpl_write_result *);
#endif
#endif
