/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_ZPL_ROOTS_H
#define AETHER_ZPL_ROOTS_H

#include "zpl-read.h"

typedef struct aether_zpl_roots {
    uint64_t attempted;
    uint64_t verified;
} aether_zpl_roots;

/* Private engine operation, once after fresh rpool creation. The owner must
 * register ZPL accounting before spa_create, keep this exact SPA open and
 * exclude other imports, mutation, rename and teardown through return. Use
 * trusted creation GUID and UTC. Supply separate writable result storage.
 * No references escape. On any error after an attempt, retire the operation
 * and inspect the disk. Counts report progress, never permission to resume.
 * Success verifies all three roots locally, before property setup and export.
 */
int aether_zpl_initialize_roots(struct spa *, uint64_t guid, uint64_t seconds,
                                uint64_t nanos, aether_zpl_roots *out);

#endif
