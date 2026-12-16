/* SPDX-License-Identifier: BSD-2-Clause */
#include "development-cc-format.h"

extern const unsigned char aether_cc_slot[AETHER_CC_SLOT_BYTES];

int main(int argc, char **argv)
{
    (void)argv;
    unsigned entry;
    if (argc != 1 || !aether_cc_entry(aether_cc_slot, &entry))
        return 126;
    /* The Owner populates this immutable RX slot before exec. The kernel
     * checks the complete runner image and grants ordinary tool authority. */
    int (*program)(void) = (int (*)(void))(uintptr_t)(aether_cc_slot + entry);
    return program();
}
