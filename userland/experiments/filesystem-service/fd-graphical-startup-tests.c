/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-zsh-process.h"
#include <assert.h>
static void p(unsigned char *raw, unsigned at, unsigned n)
{
    memcpy(raw + at, &n, 4);
}
int main(void)
{
    for (unsigned slot = 2; slot <= 3; ++slot) {
        unsigned char raw[AEFD_STARTUP_BYTES] = {0};
        memcpy(raw, AEFD_STARTUP_MAGIC, 8);
        p(raw, 8, 1);
        p(raw, 12, sizeof raw);
        memcpy(raw + 16, "AEFSH002", 8);
        p(raw, 24, 29);
        p(raw, 28, AEFD_PID_STRIDE);
        p(raw, 32, slot);
        p(raw, 36, 1);
        p(raw, 40, AEFD_PID_STRIDE + 2);
        p(raw, 44, 1);
        memcpy(raw + 48, AEFD_MAP_MAGIC, 8);
        aefd_put(raw + 48, 1, slot);
        aefd_put(raw + 48, 2, 16);
        p(raw, AEFD_FACTORY_OFFSET, 0x76050001);
        p(raw, AEFD_FACTORY_OFFSET + 4, AEFD_MODE_CONTROL);
        for (unsigned i = 0; i < 4; ++i)
            p(raw, AEFD_CREDENTIAL_OFFSET + 4 * i, 1000);
        p(raw, AEFD_ROLE_OFFSET, 1);
        struct aefd_startup_auxv observed = {0x40000100 | (slot + 1), 71, 72};
        struct aefd_zsh_snapshot snapshot;
        long pid = AEFD_PID_STRIDE + slot + 1, parent = AEFD_PID_STRIDE + 2;
        assert(aefd_zsh_snapshot_decode(raw, sizeof raw, observed, pid, parent,
                                        &snapshot));
        struct aefd_startup boot = {0};
        boot.identity.slot = slot;
        boot.hash_role = 1;
        boot.context.mode_control = AEFD_MODE_CONTROL;
        assert(!aefd_graphical_tty(&boot));
        boot.phase = 2;
        assert(aefd_graphical_tty(&boot));
        struct aefd_binding tty = {AEFD_BIND_DUPLEX_TERMINAL, 0, 1, 1};
        assert(aefd_size_tty(&boot, tty));
        assert(!aefd_size_tty(&boot, (struct aefd_binding){AEFD_BIND_FILE, 0, 0, 0}));
        tty.selector = 1;
        assert(!aefd_size_tty(&boot, tty));
        tty.selector = 0;
        boot.hash_role = 2;
        assert(!aefd_size_tty(&boot, tty));
        assert(!aefd_graphical_tty(&boot));
        boot.hash_role = 1;
        boot.identity.slot = 4;
        assert(!aefd_graphical_tty(&boot));
        boot.identity.slot = slot;
        boot.context.mode_control = 0;
        assert(!aefd_size_tty(&boot, tty));
        assert(!aefd_graphical_tty(&boot));
        p(raw, AEFD_FACTORY_OFFSET + 4,
          0); /* ordinary copied shell remains valid */
        assert(aefd_zsh_snapshot_decode(raw, sizeof raw, observed, pid, parent,
                                        &snapshot));
        p(raw, AEFD_FACTORY_OFFSET + 4, AEFD_MODE_CONTROL);
        p(raw, 40, AEFD_PID_STRIDE + 4);
        assert(!aefd_zsh_snapshot_decode(raw, sizeof raw, observed, pid,
                                         AEFD_PID_STRIDE + 4, &snapshot));
        p(raw, 40, parent);
        p(raw, AEFD_ROLE_OFFSET, 2);
        p(raw, AEFD_FACTORY_OFFSET, 0);
        assert(!aefd_zsh_snapshot_decode(raw, sizeof raw, observed, pid, parent,
                                         &snapshot));
    }
}
