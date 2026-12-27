/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-desktop.h"
#ifdef AEFD_XCB_TERMINAL
#include "fd-startup.h"
#endif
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
#ifdef AEFD_XCB_TERMINAL
    char *names[] = {"aether-terminal", "aether-terminal-2"};
    for (int i = 0; i < 2; ++i) {
        role = i ? 7 : 5;
        unsigned char raw[AEFD_STARTUP_BYTES] = {0};
        memcpy(raw + 16, "AEFSH001", 8);
        raw[24] = 29;
        raw[28] = 7;
        raw[32] = role;
        raw[36] = raw[44] = 1;
        raw[40] = 9;
        memcpy(raw + 48, AEFD_MAP_MAGIC, 8);
        raw[56] = 1;
        raw[64] = 16;
        struct aether_fs_session_identity id;
        long pid = i ? 0x100087 : 13;
        uint64_t memory = 0x40000100 | (role + 1);
        assert(aefd_terminal_identity(raw, memory, pid, 9, &id));
        assert(id.slot == role);
        assert(!aefd_terminal_identity(raw, memory, pid, 10, &id));
        assert(!aefd_terminal_identity(raw, memory, pid + 1, 9, &id));
        assert(!aefd_terminal_identity(raw, memory + 1, pid, 9, &id));
        for (unsigned at = 16; at < sizeof raw; ++at) {
            if (at >= 48 && at < 112) continue; /* validated by the map decoder */
            raw[at] ^= 1;
            assert(!aefd_terminal_identity(raw, memory, pid, 9, &id));
            raw[at] ^= 1;
        }
        raw[36] = raw[44] = 2;
        raw[40] = 16;
        assert(!aefd_terminal_identity(raw, memory, pid, 9, &id));
        long next_pid = i ? 0x100107 : 20;
        assert(!aefd_terminal_identity(raw, memory, next_pid, 16, &id));
        assert(aefd_terminal_identity(raw, memory + 256, next_pid, 16, &id));
        assert(id.slot == role && id.epoch == 2 && id.shell_generation == 2);
        raw[44] = 1;
        assert(!aefd_terminal_identity(raw, memory + 256, next_pid, 16, &id));
        char *args[] = {names[i], NULL};
        run(1, args);
        assert(main_calls == 1 && ready_calls == 1 && !restore_calls && exit_status == 42);
        args[0] = names[1 - i];
        run(1, args);
        assert(!main_calls && !ready_calls && exit_status == 143);
    }
    role = 6;
    run(1, names);
    assert(!main_calls && !ready_calls && exit_status == 143);
#else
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
#endif
    puts("desktop native entry checks pass");
    return 0;
}
