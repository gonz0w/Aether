/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_FD_HASH_IDENTITY_H
#define AETHER_FD_HASH_IDENTITY_H
#include "startup-identity-vendor.h"
#ifdef AEFD_PACKAGE_QUERY
static inline int aether_fs_query_child_pid(long pid)
{
    if (pid < (long)(AEFD_PID_STRIDE + 3U) || pid > (long)AEFD_MAX_CHILD_PID) return 0;
    unsigned suffix = (unsigned)pid - 1;
    return suffix % AEFD_PID_STRIDE >= 2 && suffix % AEFD_PID_STRIDE <= AEFD_PEER_COUNT &&
           suffix / AEFD_PID_STRIDE >= 1 && suffix / AEFD_PID_STRIDE <= AEFD_PROCESS_GENERATIONS;
}
#define aether_fs_session_child_pid aether_fs_query_child_pid
#endif
/* Hash-only nested parent labels. Kernel observations and the Rust tree supply
 * authentication; this decoder neither creates authority nor rewrites identity.
 */
static inline int aether_fs_hash_decode(const unsigned char *raw, size_t length,
                                        uint64_t memory, long pid,
                                        long actual_parent,
                                        struct aether_fs_session_identity *out)
{
    if (!raw || !out || length != 32 || memcmp(raw, "AEFSH002", 8) ||
        aether_fs_session_u32(raw + 8) != 29 ||
        aether_fs_session_u32(raw + 12) != AEFD_PID_STRIDE)
        return 0;
    unsigned slot = aether_fs_session_u32(raw + 16);
    unsigned generation = aether_fs_session_u32(raw + 20);
    unsigned parent = aether_fs_session_u32(raw + 24);
    if (slot < 1 || slot > AEFD_PEER_COUNT || generation < 1 || generation > AEFD_PROCESS_GENERATIONS ||
        aether_fs_session_u32(raw + 28) != 1 ||
        memory !=
            (UINT64_C(0x40000000) | (uint64_t)generation << 8 | (slot + 1)) ||
        pid != (long)(generation * AEFD_PID_STRIDE + slot + 1) || parent != actual_parent ||
        (slot == 1 ? generation != 1 || parent != AEFD_PID_STRIDE
                   : (parent != AEFD_PID_STRIDE + 2U && !aether_fs_session_child_pid(parent)) ||
                         parent == pid))
        return 0;
    *out = (struct aether_fs_session_identity){slot, generation, 1};
    return 1;
}
#define aether_fs_session_decode aether_fs_hash_decode
#endif
