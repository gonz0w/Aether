/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-desktop.h"
#include <string.h>
#include "fd-libc.h"
#include "fd-exec.h"
#include "aether_desktop_socket.h"

int __real_main(int, char **);
_Noreturn void __real__exit(int);
int __wrap_main(int, char **);
int __wrap_main(int argc, char **argv)
{
    if (aefd_shell_start())
        __real__exit(143);
    int64_t role = aefd_shell_role();
#ifdef AEFD_XCB_TERMINAL
    if ((role != 5 && role != 7) || argc != 1 || !argv || !argv[0] ||
        strcmp(argv[0], role == 5 ? "aether-terminal" : "aether-terminal-2"))
        __wrap__exit(143);
#else
    if (role == 3 || role == 4) {
        const char *name = role == 3 ? "/usr/libexec/aether/Xvfb"
                                     : "/usr/libexec/aether/go-command-client";
        if (!argv || !argv[0] || strcmp(argv[0], name) ||
            (role == 3 ? (argc != 2 || !argv[1] || strcmp(argv[1], ":0")) : argc != 1))
            __wrap__exit(143);
    } else if (role == 1) {
        /* Reserving these slots keeps the manager's first pipes above stdio.
         * The matched startup image must supply all three reserved streams. */
        for (int fd = 0; fd < 3; ++fd)
            if (fcntl(fd, F_GETFD) != FD_CLOEXEC)
                __wrap__exit(143);
    } else if (role == 2) {
        char *compact[5];
        if (argc != 6 ||
            !aefd_desktop_arguments(AEFD_DESKTOP_MODULE, argv, compact))
            __wrap__exit(143);
    } else {
        __wrap__exit(143);
    }
#endif
    if (aefd_shell_ready())
        __wrap__exit(143);
    if (role == 2 && aether_desktop_socket_restore())
        __wrap__exit(143);
    __wrap__exit(__real_main(argc, argv));
}
