/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-desktop.h"
#include "fd-libc.h"
#include "fd-exec.h"
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>

int __wrap_main(int, char **);
int __real_main(int, char **);
_Noreturn void __real__exit(int);
int aefd_desktop_test_fcntl(int, int, ...);
static jmp_buf stopped;
static int startup_error, ready_error, bad_stdio, direct_exit, exit_status;
static int expected_argc, main_calls, ready_calls, checked_fds;
static int restore_calls, restore_error;
static int64_t role;
static char **expected_argv;

int64_t aefd_shell_start(void) { return startup_error; }
int64_t aefd_shell_role(void) { return role; }
int64_t aefd_shell_ready(void)
{
    ++ready_calls;
    return ready_error;
}
int aefd_desktop_test_fcntl(int fd, int command, ...)
{
    assert(fd >= 0 && fd <= 2 && command == F_GETFD);
    ++checked_fds;
    return fd == bad_stdio ? 0 : FD_CLOEXEC;
}
int aether_desktop_socket_restore(void)
{
    assert(role == 2 && ready_calls == 1);
    ++restore_calls;
    return restore_error;
}
int __real_main(int argc, char **argv)
{
    assert(argc == expected_argc && argv == expected_argv && ready_calls == 1);
    assert(restore_calls == (role == 2));
    ++main_calls;
    return 42;
}
_Noreturn void __real__exit(int status)
{
    direct_exit = 1;
    exit_status = status;
    longjmp(stopped, 1);
}
_Noreturn void __wrap__exit(int status)
{
    exit_status = status;
    longjmp(stopped, 1);
}
static void run(int argc, char **argv)
{
    expected_argc = argc;
    expected_argv = argv;
    main_calls = ready_calls = checked_fds = direct_exit = restore_calls = 0;
    if (!setjmp(stopped)) {
        (void)__wrap_main(argc, argv);
        abort();
    }
}
int main(void)
{
    char *manager[] = {"fvwm3", "-f", "/etc/fvwm3/config", NULL};
    char *module[] = {AEFD_DESKTOP_MODULE, "4", "5", "none", "0", "0", NULL};
    role = 1;
    bad_stdio = -1;
    run(3, manager);
    assert(main_calls == 1 && checked_fds == 3 && exit_status == 42 &&
           !direct_exit);
    role = 2;
    run(6, module);
    assert(main_calls == 1 && !checked_fds && exit_status == 42 &&
           !direct_exit);
    restore_error = -1;
    run(6, module);
    assert(!main_calls && restore_calls == 1 && ready_calls == 1 && exit_status == 143);
    restore_error = 0;
    ready_error = -5;
    run(6, module);
    assert(!main_calls && !restore_calls && ready_calls == 1 && exit_status == 143);
    ready_error = 0;
    run(5, module);
    assert(!main_calls && !ready_calls && exit_status == 143);
    role = 3;
    run(3, manager);
    assert(!main_calls && !ready_calls && exit_status == 143);
    char *server[] = {"/usr/libexec/aether/Xvfb", ":0", NULL};
    char *helper[] = {"/usr/libexec/aether/go-command-client", NULL};
    run(2, server);
    assert(main_calls == 1 && ready_calls == 1 && !restore_calls);
    run(1, helper);
    assert(!main_calls && !ready_calls);
    role = 4;
    run(2, server);
    assert(!main_calls && !ready_calls);
    run(1, helper);
    assert(main_calls == 1 && ready_calls == 1 && !restore_calls);
    role = 1;
    bad_stdio = 1;
    run(3, manager);
    assert(!main_calls && !ready_calls && checked_fds == 2 &&
           exit_status == 143);
    bad_stdio = -1;
    ready_error = -5;
    run(3, manager);
    assert(!main_calls && ready_calls == 1 && exit_status == 143);
    startup_error = -5;
    run(3, manager);
    assert(!main_calls && !ready_calls && exit_status == 143 && direct_exit);
    puts("desktop native entry checks pass");
    return 0;
}
