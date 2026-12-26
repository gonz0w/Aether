/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-desktop.h"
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
    if (role != 1 && role != 2)
        __wrap__exit(143);
    if (role == 1) {
        /* Reserving these slots keeps the manager's first pipes above stdio.
         * The matched startup image must supply all three reserved streams. */
        for (int fd = 0; fd < 3; ++fd)
            if (fcntl(fd, F_GETFD) != FD_CLOEXEC)
                __wrap__exit(143);
    } else {
        char *compact[5];
        if (argc != 6 ||
            !aefd_desktop_arguments(AEFD_DESKTOP_MODULE, argv, compact))
            __wrap__exit(143);
    }
    if (aefd_shell_ready())
        __wrap__exit(143);
    if (role == 2 && aether_desktop_socket_restore())
        __wrap__exit(143);
    __wrap__exit(__real_main(argc, argv));
}
