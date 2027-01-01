/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-desktop.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

static void refused(const char *path, char *const argv[])
{
    char sentinel[] = "unchanged";
    char *compact[5] = {sentinel, sentinel, sentinel, sentinel, sentinel};
    assert(!aefd_desktop_arguments(path, argv, compact));
    for (unsigned i = 0; i < 5; ++i)
        assert(compact[i] == sentinel);
}

int main(void)
{
    char *argv[] = {
        AEFD_DESKTOP_MODULE, "4", "5", "none", "0", "abcdef", NULL, NULL};
    char *compact[5];
    assert(aefd_desktop_arguments(AEFD_DESKTOP_MODULE, argv, compact));
    assert(compact[0] == argv[1] && compact[1] == argv[2] &&
           compact[2] == argv[4] && compact[3] == argv[5] && !compact[4]);
    for (int write_fd = 0; write_fd < 16; ++write_fd)
        for (int read_fd = 0; read_fd < 16; ++read_fd) {
            char write_text[3], read_text[3];
            snprintf(write_text, sizeof write_text, "%d", write_fd);
            snprintf(read_text, sizeof read_text, "%d", read_fd);
            argv[1] = write_text;
            argv[2] = read_text;
            assert(aefd_desktop_arguments(AEFD_DESKTOP_MODULE, argv, compact) ==
                   (write_fd != read_fd));
        }
    argv[1] = "4";
    argv[2] = "5";
    const char *bad_fd[] = {"", "-1", "+1", "01", "16", "100", "1x"};
    const char *bad_hex[] = {"",  "00", "0x1", "A", "-1", "10000000000000000",
                             "1g"};
    for (unsigned field = 1; field <= 5; ++field) {
        char *saved = argv[field];
        argv[field] = NULL;
        refused(AEFD_DESKTOP_MODULE, argv);
        argv[field] = saved;
        if (field == 3)
            continue;
        const char **bad = field < 3 ? bad_fd : bad_hex;
        for (unsigned i = 0; i < 7; ++i) {
            argv[field] = (char *)bad[i];
            refused(AEFD_DESKTOP_MODULE, argv);
        }
        argv[field] = saved;
    }
    argv[4] = "ffffffffffffffff";
    assert(aefd_desktop_arguments(AEFD_DESKTOP_MODULE, argv, compact));
    char *selected = argv[0];
#ifdef AEFD_DESKTOP_STOCK
    argv[0] = "/usr/local/libexec/fvwm3/1.1.6/FvwmMFL";
#else
    argv[0] = "/usr/local/libexec/fvwm3/1.1.6/FvwmDesktop";
#endif
    refused(argv[0], argv);
    argv[0] = selected;
    refused("FvwmMFL", argv);
    refused(NULL, argv);
    refused(AEFD_DESKTOP_MODULE, NULL);
    argv[0] = "FvwmMFL";
    refused(AEFD_DESKTOP_MODULE, argv);
    argv[0] = AEFD_DESKTOP_MODULE;
    argv[3] = "None";
    refused(AEFD_DESKTOP_MODULE, argv);
    argv[3] = "none";
    argv[6] = "extra";
    refused(AEFD_DESKTOP_MODULE, argv);
    puts("desktop invocation boundary checks pass");
    return 0;
}
