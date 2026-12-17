/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_PACKAGE_REMOVAL_READBACK_H
#define AETHER_PACKAGE_REMOVAL_READBACK_H
#include <sys/spa.h>
/* Exclusive borrowed readonly SPA. Compiled pins select one checkpoint.
 * Output is candidate data only. Publish after readonly disown, SPA eviction,
 * runtime shutdown and resource health. Failure zeros the complete output.
 * identity is pool,dataset,root object,generation, all little-endian64.
 * remaining fields are exact intent, complete observed metadata/content and
 * preserved unrelated metadata/content SHA256. Compare preserved across boots.
 * Compile this provider instead of all other ZPL providers. No writer API.
 */
struct aether_package_removal_observation {
    unsigned char identity[32], intent[32], observed[32], preserved[32];
};
int aether_package_removal_readback(
    spa_t *, struct aether_package_removal_observation *);
#endif
