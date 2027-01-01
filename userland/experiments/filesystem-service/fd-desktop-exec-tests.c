/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-desktop.h"
#include "fd-exec.h"
#include <assert.h>
#include <errno.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>

int aefd_desktop_test_execve(const char *, char *const[], char *const[]);
int aefd_desktop_test_execvp(const char *, char *const[]);
unsigned long aefd_desktop_test_auxv(unsigned long);
_Noreturn void __real__exit(int);
static struct aefd_fork shell;
static unsigned executions, exits;
static int fail_stop;
static int64_t result = -ENOENT;
static jmp_buf stopped;

struct aefd_fork *aefd_shell_fork_context(void) { return &shell; }
unsigned long aefd_desktop_test_auxv(unsigned long key)
{
    assert(key >= 0xa000 && key <= 0xa002);
    return key - 0xa000 + 100;
}
int64_t aefd_startup_ready(struct aefd_startup *boot)
{
    assert(boot == &shell.boot);
    return 0;
}
int64_t aefd_exec(struct aefd_fork *f, struct aefd_startup_auxv aux,
                  const char *path, char *const argv[], char *const envp[])
{
    assert(f == &shell && aux.memory == 100 && aux.input == 101 &&
           aux.output == 102);
#ifdef AEFD_DESKTOP_STOCK
    assert(!strcmp(path, "FvwmDesktop"));
#else
    assert(!strcmp(path, "FvwmMFL"));
#endif
    assert(!strcmp(argv[0], "4") && !strcmp(argv[1], "5") &&
           !strcmp(argv[2], "0") && !strcmp(argv[3], "abcdef") && !argv[4]);
    assert(envp && !envp[0]);
    ++executions;
    if (fail_stop)
        shell.phase = AEFD_FORK_FAILED;
    return result;
}
_Noreturn void __real__exit(int status)
{
    assert(status == 126);
    ++exits;
    longjmp(stopped, 1);
}
int main(void)
{
    char *argv[] = {AEFD_DESKTOP_MODULE, "4", "5", "none", "0", "abcdef", NULL};
    char *envp[] = {"UNTRUSTED=not-forwarded", NULL};
    errno = 0;
    assert(aefd_desktop_test_execve(AEFD_DESKTOP_MODULE, argv, envp) == -1 &&
           errno == ENOENT && executions == 1);
    assert(aefd_desktop_test_execvp(AEFD_DESKTOP_MODULE, argv) == -1 &&
           errno == ENOENT && executions == 2);
    assert(aefd_desktop_test_execvp("FvwmMFL", argv) == -1 && errno == EACCES &&
           executions == 2);
    argv[2] = "4";
    assert(aefd_desktop_test_execve(AEFD_DESKTOP_MODULE, argv, envp) == -1 &&
           errno == EACCES && executions == 2);
    argv[2] = "5";
    result = -5000;
    assert(aefd_desktop_test_execvp(AEFD_DESKTOP_MODULE, argv) == -1 &&
           errno == EIO);
    fail_stop = 1;
    if (!setjmp(stopped)) {
        (void)aefd_desktop_test_execvp(AEFD_DESKTOP_MODULE, argv);
        abort();
    }
    assert(exits == 1 && executions == 4);
    puts("desktop native exec adapter checks pass");
    return 0;
}
