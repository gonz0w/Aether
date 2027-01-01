/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual helper entry with counted startup, ready and exit leaves. */
#define AEFD_ZSH_PROCESS_BINDINGS
#define AEFD_ZSH_HELPER_ENTRY
#define AEFD_PACKAGE_HASH
#define AEFD_PACKAGE_QUERY
#define AEFD_PACKAGE_IMPORT
#define AEFD_DEVELOPMENT
#define AEFD_RESCUE_TOOLS
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#include "../filesystem-service/fd-zsh-helper-entry.c"
static jmp_buf stopped;
static int exit_status, starts, ready_calls, main_calls, bad_start, bad_ready;
static int64_t identity = 2;
static unsigned hash_role = 2;
int64_t aefd_shell_start(void) { ++starts; return bad_start ? -1 : 0; }
int64_t aefd_shell_role(void) { return identity; }
unsigned aefd_shell_hash_role(void) { return hash_role; }
int64_t aefd_shell_ready(void) { ++ready_calls; return bad_ready ? -1 : 0; }
int __real_main(int argc, char **argv)
{
    assert(argc == 1 && argv && aefd_rescue_name(argv[0]));
    ++main_calls;
    return 17;
}
_Noreturn void __real__exit(int code) { exit_status = code; longjmp(stopped, 1); }
_Noreturn void __wrap__exit(int code) { __real__exit(code); }
static void check(int argc, char **argv, int expected, int startup)
{
    starts = ready_calls = main_calls = 0;
    if (!setjmp(stopped)) __wrap_main(argc, argv);
    assert(exit_status == expected && starts == startup);
    assert(main_calls == (expected == 17));
}
int main(void)
{
    char *names[] = {"[", "basename", "cat", "dirname", "echo", "false", "head", "ln",
        "mkdir", "mktemp", "printf", "pwd", "rmdir", "test", "true", "wc"};
    for (unsigned i = 0; i < sizeof names / sizeof names[0]; ++i) {
        char *args[] = {names[i], NULL};
        check(1, args, 17, 1);
        assert(ready_calls == 1);
    }
    char *bad[] = {"", ":", "[[", "toybox", "/bin/echo", "./echo", "../echo", "echo/", "ECHO",
                   "grep", "cut", "wc ", "pwd\n", NULL};
    for (unsigned i = 0; i < sizeof bad / sizeof bad[0]; ++i) {
        char *args[] = {bad[i], NULL};
        check(1, args, 126, 0);
        assert(!ready_calls);
    }
    char *args[] = {"echo", NULL};
    check(0, args, 126, 0);
    check(-1, args, 126, 0);
    check(1, NULL, 126, 0);
    bad_start = 1; check(1, args, 143, 1); bad_start = 0;
    identity = 1; check(1, args, 143, 1); identity = AEFD_PEER_COUNT + 1;
    check(1, args, 143, 1); identity = 2;
    hash_role = 1; check(1, args, 143, 1); hash_role = 2;
    bad_ready = 1; check(1, args, 143, 1);
    puts("RESCUE_ENTRY_PASS 16 admitted names and 22 refused entries");
    return 0;
}
