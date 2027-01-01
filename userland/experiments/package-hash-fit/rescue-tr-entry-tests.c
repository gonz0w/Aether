/* SPDX-License-Identifier: BSD-2-Clause */
#define AEFD_ZSH_PROCESS_BINDINGS
#define AEFD_ZSH_HELPER_ENTRY
#define AEFD_PACKAGE_HASH
#define AEFD_PACKAGE_QUERY
#define AEFD_PACKAGE_IMPORT
#define AEFD_DEVELOPMENT
#define AEFD_RESCUE_TR
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
static _Noreturn void finish_stdio(int);
#define exit finish_stdio
#include "../filesystem-service/fd-zsh-helper-entry.c"
#undef exit
static jmp_buf stopped;
static int exit_status, starts, ready_calls, main_calls, rejected, exits;
int64_t aefd_shell_start(void) { ++starts; return rejected; }
int64_t aefd_shell_role(void) { return 2; }
unsigned aefd_shell_hash_role(void) { return 2; }
int64_t aefd_shell_ready(void) { ++ready_calls; return 0; }
int __real_main(int argc, char **argv)
{
    assert(argc == 3 && aefd_rescue_tr_word(argv[0], "tr"));
    ++main_calls;
    return 17;
}
_Noreturn void __real__exit(int code) { exit_status = code; longjmp(stopped, 1); }
_Noreturn void __wrap__exit(int code) { __real__exit(code); }
static _Noreturn void finish_stdio(int code)
{
    ++exits;
    __wrap__exit(code);
}
static void check(int argc, char **argv, char **envp, int expected, int startup)
{
    exits = starts = ready_calls = main_calls = 0;
    environ = envp;
    if (!setjmp(stopped)) __wrap_main(argc, argv);
    assert(exits == (expected == 17));
    assert(exit_status == expected && starts == startup && main_calls == (expected == 17));
}
int main(void)
{
    char *args[] = {"tr", "-d", "[:space:]", NULL, NULL};
    char *env[] = {NULL};
    check(3, args, env, 17, 1);
    assert(ready_calls == 1);
    const char *bad[] = {"/bin/tr", "toybox", "TR", "tr ", "", NULL};
    for (unsigned i = 0; i < sizeof bad / sizeof bad[0]; ++i) {
        args[0] = (char *)bad[i]; check(3, args, env, 126, 0);
    }
    args[0] = "tr";
    args[1] = "--delete"; check(3, args, env, 126, 0);
    args[1] = NULL; check(3, args, env, 126, 0);
    args[1] = "-d";
    args[2] = "[:blank:]"; check(3, args, env, 126, 0);
    args[2] = NULL; check(3, args, env, 126, 0);
    args[2] = "[:space:]";
    args[3] = "extra"; check(3, args, env, 126, 0); args[3] = NULL;
    check(2, args, env, 126, 0); check(4, args, env, 126, 0);
    check(3, NULL, env, 126, 0); check(3, args, NULL, 126, 0);
    char *with_env[] = {"LC_ALL=C", NULL}; check(3, args, with_env, 126, 0);
    rejected = 1; check(3, args, env, 143, 1);
    puts("RESCUE_TR_ENTRY_PASS");
}
