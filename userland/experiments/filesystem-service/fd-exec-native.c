/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-exec.h"
#ifdef AEFD_DESKTOP
#include "fd-desktop.h"
#endif
#include <unistd.h>
#include <errno.h>
#ifdef AEFD_DESKTOP_HOST_TEST
unsigned long aefd_desktop_test_auxv(unsigned long);
#define getauxval aefd_desktop_test_auxv
#define execve aefd_desktop_test_execve
#define execvp aefd_desktop_test_execvp
int execve(const char *, char *const[], char *const[]);
int execvp(const char *, char *const[]);
#else
#include <sys/auxv.h>
#endif
_Noreturn void __real__exit(int);
int64_t aefd_shell_ready(void)
{
    return aefd_startup_ready(&aefd_shell_fork_context()->boot);
}
static int execute(const char *path, char *const argv[], char *const envp[], int failure)
{
#ifdef AEFD_DESKTOP
    char *compact[5], *empty[] = {NULL};
    if (!aefd_desktop_arguments(path, argv, compact)) {
        errno = EACCES;
        return -1;
    }
    /* The owner supplies a closed desktop environment. Compact only after
     * validating the actual manager invocation, before any transport effect. */
    (void)envp;
    path = AEFD_DESKTOP_NAME;
    argv = compact;
    envp = empty;
#endif
    struct aefd_fork *f = aefd_shell_fork_context();
    struct aefd_startup_auxv observed = {getauxval(0xa000), getauxval(0xa001),
                                         getauxval(0xa002)};
    int64_t result = aefd_exec(f, observed, path, argv, envp);
    if (f->phase == AEFD_FORK_FAILED)
        __real__exit(failure);
    errno = result < 0 && result >= -4095 ? (int)-result : EIO;
    return -1;
}

int execve(const char *path, char *const argv[], char *const envp[])
{
    return execute(path, argv, envp, 126);
}

#ifdef AEFD_DESKTOP
int execvp(const char *path, char *const argv[])
{
    return execute(path, argv, NULL, 126);
}
#endif

#if defined(AEFD_DEVELOPMENT_CC) && !defined(AEFD_MAKE_RECIPES)
/* Unknown exchange ends the copied shell. Do not turn it into a known
 * selection refusal or retry it. A committed program may itself exit 126. */
int aether_public_exec(const char *path, char *const argv[], char *const envp[])
{
    return execute(path, argv, envp, 1);
}
#endif
