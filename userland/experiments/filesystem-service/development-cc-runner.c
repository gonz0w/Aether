/* SPDX-License-Identifier: BSD-2-Clause */
#include "development-cc-format.h"
#include <stdio.h>

extern const unsigned char aether_cc_slot[AETHER_CC_SLOT_BYTES];
extern int aether_cc_enter(const unsigned char *, int, char **);

int main(int argc, char **argv)
{
    unsigned entry;
    if (argc < 1 || argc > 9 || !aether_cc_entry(aether_cc_slot, &entry))
        return 126;
    /* The Owner populates this immutable RX slot before exec. The kernel
     * checks the complete runner image and grants ordinary tool authority. */
    if (argc > 1) {
        --argc;
        ++argv;
    }
    int status = aether_cc_enter(aether_cc_slot + entry, argc, argv);
    return fflush(stdout) && !status ? 1 : status;
}
