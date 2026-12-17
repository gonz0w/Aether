/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_ZPL_REMOVAL_H
#define AETHER_ZPL_REMOVAL_H
#include "zpl-mutate.h"
#if !defined(AETHER_FS_PACKAGE_REMOVAL) || !defined(AETHER_FS_PACKAGE_IMPORT)
#error "Removal requires its dedicated import-backed selection"
#endif
/* Private trusted Owner calls under the exclusive view/SPA borrow. The Owner
 * supplies held identities, excludes aliases, verifies the full intent and
 * surviving tree before every call, and confines progress to that intent's
 * transaction directory. No client raw identity or path is accepted here.
 * step selects the canonical nine-effect bytecount cleanup. progress is a
 * single-link private 0600 file of 32 raw pin bytes followed by 9 prefix bytes.
 * One assigned DMU transaction contains the effect and its confirmation byte.
 * Assigned errors may have partial effects and must retire the session. A
 * missing confirmation never authorizes replay. SYNCED retains the existing
 * write-result meaning; successful export and cold readback remain required.
 */
int aether_zpl_remove_confirmed(
    aether_zpl_view *, uint64_t directory, uint64_t directory_generation,
    const unsigned char *name, size_t length, uint64_t object,
    uint64_t generation, uint64_t seconds, uint64_t nanos,
    uint64_t progress_object, uint64_t progress_generation,
    const unsigned char *pin, uint64_t step, aether_zpl_write_result *);
/* Immutable borrowed input of at most 4096 bytes and disjoint 32-byte output.
 * Invalid represented inputs clear the output. No pointer is retained. */
void aether_zpl_removal_hash(const unsigned char *, size_t, unsigned char *);
/* Observations only. Pool clones can retain these values. Media lineage and
 * the retained root/object generations remain the caller's obligations. */
int aether_zpl_removal_identity(aether_zpl_view *, uint64_t *pool,
                                uint64_t *dataset);
#endif
