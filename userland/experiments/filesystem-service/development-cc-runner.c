/* SPDX-License-Identifier: BSD-2-Clause */
#include "development-cc-format.h"
#include "development-cc-arguments.h"
#include <errno.h>
#include <stdio.h>
#include <unistd.h>
#include <string.h>

_Alignas(16) unsigned char aether_cc_data[AETHER_CC_DATA_BYTES];

extern const unsigned char aether_cc_slot[AETHER_CC_SLOT_BYTES];
extern int aether_cc_enter(const unsigned char *, int, char **);

/* FILE stays private to sealed musl. The Owner independently checks explicit
 * reads and exclusive creations against the committed launch. */
extern FILE *__real_fopen(const char *, const char *);
FILE *__wrap_fopen(const char *path, const char *mode)
{
    if (!mode || (strcmp(mode, "r") && strcmp(mode, "rb") &&
                  strcmp(mode, "wx") && strcmp(mode, "wbx"))) {
        errno = EACCES;
        return NULL;
    }
    return __real_fopen(path, mode);
}

/* Musl fclose calls this callback, including for inherited streams. Use the
 * Aether descriptor provider, never musl's raw close operation. */
int __stdio_close(FILE *file) { return close(fileno(file)); }

FILE *__aether_stdin(void) { return stdin; }
FILE *__aether_stdout(void) { return stdout; }
FILE *__aether_stderr(void) { return stderr; }

int main(int argc, char **argv)
{
    struct aether_cc_layout layout;
    uintptr_t delta = (uintptr_t)aether_cc_data - (uintptr_t)aether_cc_slot;
    if (argc < 1 || argc > 9 || !aether_cc_layout(aether_cc_slot, delta, &layout))
        return 126;
    struct aecc_run cmd;
    if (!aecc_run_parse(argv, &cmd)) return 126;
    /* Each launch has a private, non-executable BSS allocation. Never
     * relocate or write to the executable mapping after admission. */
    memset(aether_cc_data, 0, sizeof aether_cc_data);
    memcpy(aether_cc_data, aether_cc_slot + layout.initial, layout.initialized);
    /* The Owner populates this immutable RX slot before exec. The kernel
     * checks the complete runner image and grants ordinary tool authority. */
    if (argc > 1) {
        argc -= (int)cmd.program;
        argv += cmd.program;
    }
    int status = aether_cc_enter(aether_cc_slot + layout.entry, argc, argv);
    return fflush(stdout) && !status ? 1 : status;
}
