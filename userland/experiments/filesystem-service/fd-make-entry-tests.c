/* SPDX-License-Identifier: BSD-2-Clause */
#include <assert.h>
#include <setjmp.h>
#include "fd-zsh-helper-entry.c"

static jmp_buf done;
static char *args[] = {"/pkg/make", "--version", NULL};
static char *env[] = {"PATH=/pkg", "LC_ALL=C", "HOME=/home", "PWD=/home",
                      "ROOT=/pkg", "TMPDIR=/home", NULL};
static int rejected, calls, result;

int64_t aefd_shell_start(void) { return 0; }
int64_t aefd_shell_role(void) { return 2; }
unsigned aefd_shell_hash_role(void) { return 3; }
int64_t aefd_shell_ready(void) { return rejected; }

int __real_main(int argc, char **argv, char **envp)
{
    assert(argc == 2 && argv == args && envp == env);
    ++calls;
    return 17;
}
_Noreturn void __real__exit(int status)
{
    result = status;
    longjmp(done, 1);
}
_Noreturn void __wrap__exit(int status) { __real__exit(status); }

int main(void)
{
    rejected = 1;
    if (!setjmp(done))
        __wrap_main(2, args, env);
    assert(result == 143 && calls == 0);
    rejected = 0;
    if (!setjmp(done))
        __wrap_main(2, args, env);
    assert(result == 17 && calls == 1);
    return 0;
}
