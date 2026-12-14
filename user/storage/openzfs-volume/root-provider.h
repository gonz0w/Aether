/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_ROOT_PROVIDER_H
#define AETHER_ROOT_PROVIDER_H
#include "zpl-metadata.h"

#ifdef AETHER_ROOT_SETTINGS
#define AETHER_INSTALL_FILES 6U
#else
#define AETHER_INSTALL_FILES 5U
#endif
#define AETHER_INSTALL_RECORD (AETHER_INSTALL_FILES - 1U)
#define AETHER_INSTALL_SETTINGS_BYTES 80U

/* Installer-only, serialized private provider. The build supplies all names and
 * contents. The enclosing one-shot partition grant owns authority. The three
 * executable slots use0700 and uid/gid0, remaining slots use0600. Expected
 * identities, close-before-retirement and irreversible-error rules still apply.
 */
int aether_zpl_install_create(aether_zpl_view *, uint64_t, uint64_t, unsigned,
    uint64_t, uint64_t, aether_zpl_node *, aether_zpl_write_result *);
int aether_zpl_install_available(aether_zpl_view *, uint64_t *);
int aether_zpl_install_getattr(aether_zpl_view *, uint64_t, uint64_t,
    aether_zpl_metadata *);
#endif
