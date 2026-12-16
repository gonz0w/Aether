/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-protocol.h"
#include "fd-hash-identity.h"
#include <assert.h>

static void word(unsigned char *raw, unsigned at, unsigned value)
{
    for (unsigned i = 0; i < 4; ++i) raw[at + i] = (unsigned char)(value >> (i * 8));
}

int main(void)
{
#if defined(AEFD_DEVELOPMENT_CC) || defined(AEFD_CC_GENERATIONS)
    assert(AEFD_PROCESS_GENERATIONS == 96);
#else
    assert(AEFD_PROCESS_GENERATIONS == 48);
#endif
    assert(AEFD_PIPE_GENERATIONS == 64);
    for (unsigned generation = 1; generation <= AEFD_PROCESS_GENERATIONS + 1; ++generation) {
        for (unsigned slot = 2; slot <= AEFD_PEER_COUNT; ++slot) {
            unsigned char raw[32] = "AEFSH002";
            word(raw, 8, 29); word(raw, 12, AEFD_PID_STRIDE);
            word(raw, 16, slot); word(raw, 20, generation);
            word(raw, 24, AEFD_PID_STRIDE + 2); word(raw, 28, 1);
            const uint64_t memory = UINT64_C(0x40000000) | (uint64_t)generation << 8 | (slot + 1);
            const long pid = generation * AEFD_PID_STRIDE + slot + 1;
            struct aether_fs_session_identity observed;
            const int valid = generation <= AEFD_PROCESS_GENERATIONS;
            assert(aether_fs_hash_decode(raw, sizeof raw, memory, pid,
                                        AEFD_PID_STRIDE + 2, &observed) == valid);
            assert(!aether_fs_hash_decode(raw, sizeof raw, memory ^ 256, pid,
                                         AEFD_PID_STRIDE + 2, &observed));
            assert(!aether_fs_hash_decode(raw, sizeof raw, memory, pid + AEFD_PID_STRIDE,
                                         AEFD_PID_STRIDE + 2, &observed));
        }
    }
    return 0;
}
