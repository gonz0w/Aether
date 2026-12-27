/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_FD_STARTUP_H
#define AETHER_FD_STARTUP_H
#include "fd-context.h"
#ifdef AEFD_PACKAGE_HASH
#include "fd-hash-identity.h"
#else
#include "startup-identity-vendor.h"
#endif
#ifdef AEFD_PACKAGE_IMPORT
#define AEFD_STARTUP_BYTES 516U
#elif defined(AEFD_PACKAGE_QUERY)
#define AEFD_STARTUP_BYTES 408U
#elif defined(AEFD_ZSH_FILESYSTEM_BINDINGS)
#define AEFD_STARTUP_BYTES 336U
#else
#define AEFD_STARTUP_BYTES 304U
#endif
struct aefd_startup_auxv {
    uint64_t memory, input, output;
};
#ifdef AEFD_XCB_TERMINAL
/* Direct workers in either graphical session. These bindings validate a greeting on
 * the delegated channel. Only the owner can grant the corresponding role. */
static inline int aefd_terminal_identity(const unsigned char raw[AEFD_STARTUP_BYTES],
                                         uint64_t memory, long pid, long parent,
                                         struct aether_fs_session_identity *id)
{
    unsigned slot = aether_fs_session_u32(raw + 32);
    unsigned epoch = aether_fs_session_u32(raw + 36);
    if (epoch < 1 || epoch > 2 || (slot != 5 && slot != 7) || memcmp(raw + 16, "AEFSH001", 8) ||
        aether_fs_session_u32(raw + 24) != 29 || aether_fs_session_u32(raw + 28) != 7 ||
        aether_fs_session_u32(raw + 40) != epoch * 7 + 2 ||
        aether_fs_session_u32(raw + 44) != epoch || parent != epoch * 7 + 2 ||
        pid != (slot == 5 ? epoch * 7 + 6 : 0x100000 + epoch * 128 + 7) ||
        memory != (0x40000000U | (epoch << 8) | (slot + 1)))
        return 0;
    /* Empty descriptor rows, sources, history, factory and MODE only. */
    for (unsigned i = 48 + 64; i < AEFD_STARTUP_BYTES; ++i)
        if (raw[i]) return 0;
    *id = (struct aether_fs_session_identity){slot, epoch, epoch};
    return 1;
}
#endif
#ifdef AEFD_DEVELOPMENT_DESKTOP
static inline int aefd_graphical_shell(const unsigned char *raw,
                                       struct aether_fs_session_identity identity)
{
    return (identity.slot == 2 || identity.slot == 3) &&
        aether_fs_session_u32(raw + 40) == AEFD_PID_STRIDE + 2U &&
        aether_fs_session_u32(raw + AEFD_ROLE_OFFSET) == 1 &&
        aether_fs_session_u32(raw + AEFD_FACTORY_OFFSET + 4) == AEFD_MODE_CONTROL;
}
#endif
/* Fresh zeroed, stable exclusive storage outside init stack. No other greeting
 * consumer. All supplied observations/transport must be actual delegated native
 * inputs; injected calls exist for host qualification only. No copy/rebase or
 * old-profile fallback. Successful startup transfers endpoint borrows to
 * context.
 */
struct aefd_startup {
    struct aefd_context context;
    struct aether_fs_session_identity identity;
#ifdef AEFD_ZSH_PROCESS_BINDINGS
    unsigned char
        scratch[32U + AEFD_STARTUP_BYTES]; /* Selected fork prefix plus complete startup. */
#else
    unsigned char scratch[AEFD_STARTUP_BYTES];
#endif
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
    uint32_t credentials[4]; /* Advisory AECAT002 values, never authority. */
#endif
#ifdef AEFD_PACKAGE_HASH
    unsigned hash_role;
#endif
    int phase, close_attempted;
    int64_t status;
    struct aefd_close_result closed;
};
#ifdef AEFD_DEVELOPMENT_DESKTOP
/* Only use after startup validated the actual parent, PID and greeting.
 * A copied shell has no MODE grant even when it reuses a graphical slot. */
static inline int aefd_graphical_tty(const struct aefd_startup *boot)
{
    return boot->phase == 2 && boot->hash_role == 1 &&
           (boot->identity.slot == 2 || boot->identity.slot == 3) &&
           boot->context.mode_control == AEFD_MODE_CONTROL;
}
/* Called after the current session has resolved a valid descriptor. Zsh
 * moves its controlling /dev/tty alias to a private duplex descriptor. */
static inline int aefd_size_tty(const struct aefd_startup *boot,
                                struct aefd_binding binding)
{
    return boot->context.mode_control == AEFD_MODE_CONTROL &&
           ((binding.kind == AEFD_BIND_TERMINAL && binding.selector <= 2) ||
            (binding.kind == AEFD_BIND_DUPLEX_TERMINAL && !binding.selector &&
             aefd_graphical_tty(boot)));
}
#endif
int64_t aefd_startup_start(struct aefd_startup *, aefd_native_call, void *,
                           struct aefd_startup_auxv);
/* Target entry obtains auxv and uses int81 PID/PPID/channel/mask observations.
 * This is not yet called by the selected ABI29 shell or a matching dispatcher.
 */
int64_t aefd_startup_native(struct aefd_startup *);
#endif
