/* SPDX-License-Identifier: BSD-2-Clause */
#define AEFD_ZSH_PROCESS_BINDINGS
#define AEFD_ZSH_HELPER_ENTRY
#define AEFD_PACKAGE_HASH
#define AEFD_PACKAGE_QUERY
#define AEFD_PACKAGE_IMPORT
#define AEFD_DEVELOPMENT
#define AEFD_RESCUE_SET
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
static _Noreturn void finish_stdio(int);
#define exit finish_stdio
#include "../filesystem-service/fd-zsh-helper-entry.c"
#undef exit
static jmp_buf stopped;
static int exit_status, starts, mains, finishes, failed;
static int64_t role = 2;
int64_t aefd_shell_start(void) { ++starts; return failed; }
int64_t aefd_shell_role(void) { return role; }
unsigned aefd_shell_hash_role(void) { return 2; }
int64_t aefd_shell_ready(void) { return 0; }
int __real_main(int argc, char **argv)
{
    assert(argc > 0 && !strcmp(argv[0], AEFD_RESCUE_NAME));
    ++mains;
    return 17;
}
_Noreturn void __real__exit(int code) { exit_status = code; longjmp(stopped, 1); }
_Noreturn void __wrap__exit(int code) { __real__exit(code); }
static _Noreturn void finish_stdio(int code) { ++finishes; __wrap__exit(code); }
static void check(int argc, char **argv, char **envp, int expected, int startup)
{
    finishes = starts = mains = 0;
    environ = envp;
    if (!setjmp(stopped)) __wrap_main(argc, argv);
    assert(exit_status == expected && starts == startup);
    assert(mains == (expected == 17) && finishes == (expected == 17));
}
int main(void)
{
    char *rows[][7] = {
        {"awk", "{print $1}", NULL}, {"chmod", "600", "/missing", NULL},
        {"cmp", "/missing", "/absent", NULL}, {"cp", "/missing", "/absent", NULL},
        {"find", "/missing", "-print", NULL}, {"grep", "-F", "Aether", NULL},
        {"ls", "/missing", NULL}, {"mv", "/missing", "/absent", NULL},
        {"rm", "/missing", NULL}, {"sed", "s/old/new/g", NULL},
        {"sha256sum", NULL}, {"sort", "--parallel=1", "-S", "64K", NULL},
        {"stty", "-a", NULL}, {"tail", "-n", "2", NULL}, {"tr", "-d", "[:space:]", NULL},
    };
#ifdef AEFD_RESCUE_PATHS
    rows[3][1] = "/home/backup";
    rows[3][2] = "/home/active";
    rows[6][1] = "/home/active";
    rows[7][1] = "/home/active";
    rows[7][2] = "/home/moved";
    rows[8][1] = "/home/moved";
#endif
    char *empty[] = {NULL};
    unsigned own = 99;
    for (unsigned i = 0; i < 15; ++i) {
        int argc = 0;
        while (rows[i][argc]) ++argc;
        int same = !strcmp(rows[i][0], AEFD_RESCUE_NAME);
        check(argc, rows[i], empty, same ? 17 : 126, same);
        if (same) own = i;
    }
    assert(own < 15);
    char **argv = rows[own];
    int argc = 0; while (argv[argc]) ++argc;
    char *env[] = {"LC_ALL=C", NULL}; check(argc, argv, env, 126, 0);
    check(argc, argv, NULL, 126, 0); check(0, argv, empty, 126, 0);
    check(21, argv, empty, 126, 0); check(argc, NULL, empty, 126, 0);
    char *save = argv[0]; argv[0] = "/bin/" AEFD_RESCUE_NAME;
    check(argc, argv, empty, 126, 0); argv[0] = save;
    argv[argc] = "extra"; check(argc, argv, empty, 126, 0); argv[argc] = NULL;
    if (argc > 1) {
        save = argv[1]; argv[1] = "tampered"; check(argc, argv, empty, 126, 0); argv[1] = save;
    }
#ifdef AEFD_RESCUE_BACKUP
    if (own == 2 || own == 3 || own == 8 || own == 10) {
        char *nested[] = {argv[0], "/home/d/a", NULL, NULL};
        int pair = own == 2 || own == 3;
        if (pair) nested[2] = "/home/file";
        check(2 + pair, nested, empty, 17, 1);
        if (pair) {
            nested[2] = "/home/d/b";
            check(3, nested, empty, 126, 0);
            nested[1] = "/home/file";
            check(3, nested, empty, 17, 1);
            nested[2] = "/home/file";
        }
        char *invalid[] = {"/home/.d/a", "/home/d/..", "/home/d/a/b",
                           "/home/d/", "/home//a", "/home/d/123456789012345"};
        for (unsigned i = 0; i < sizeof invalid / sizeof invalid[0]; ++i) {
            nested[1] = invalid[i];
            check(2 + pair, nested, empty, 126, 0);
        }
    }
#endif
#ifdef AEFD_RESCUE_NAMES
    if (own == 3 || own == 6 || own == 7 || own == 8) {
        argv[1] = "/home/_SAFE_1234567890";
        check(argc, argv, empty, 17, 1);
        if (argc == 3) {
            char *second = argv[2];
            argv[2] = argv[1];
            check(argc, argv, empty, 126, 0);
            argv[2] = "/pkg/x";
            check(argc, argv, empty, 126, 0);
            argv[2] = second;
        }
        char *bad[] = {"/home/", "/home/.secret", "/home/a..b", "/home/a/b/c",
                       "/home/12345678901234567", "/home/-f", "/home/a b", "/pkg/x"};
        for (unsigned i = 0; i < sizeof bad / sizeof bad[0]; ++i) {
            argv[1] = bad[i];
            check(argc, argv, empty, 126, 0);
        }
        argv[1] = "/home/A-1.cfg";
    }
#endif
#ifdef AEFD_RESCUE_INSPECT
    if (own == 2 || own == 5 || own == 9 || own == 10 || own == 13) {
        if (own == 2) {
            argv[1] = "/home/log";
            argv[2] = argv[1];
            check(argc, argv, empty, 126, 0);
        } else {
            ++argc;
        }
        argv[argc - 1] = "/home/_SAFE_1234567890";
        check(argc, argv, empty, 17, 1);
        argv[argc] = "extra";
        check(argc + 1, argv, empty, 126, 0);
        argv[argc] = NULL;
        argv[argc - 1] = "/home/../log";
        check(argc, argv, empty, 126, 0);
        argv[argc - 1] = "/home/file";
        char *first = argv[1];
        argv[1] = "-i";
        check(argc, argv, empty, 126, 0);
        argv[1] = first;
    }
#endif
#ifdef AEFD_RESCUE_TRANSFORM
    if (own == 0 || own == 11) {
        argv[argc++] = "/home/_SAFE_1234567890";
        check(argc, argv, empty, 17, 1);
        argv[argc] = "/home/extra";
        check(argc + 1, argv, empty, 126, 0);
        argv[argc] = NULL;
        argv[argc - 1] = "/home/../x";
        check(argc, argv, empty, 126, 0);
        argv[argc - 1] = "/home/log";
        save = argv[1];
        argv[1] = "-f";
        check(argc, argv, empty, 126, 0);
        argv[1] = save;
    }
#endif
#ifdef AEFD_RESCUE_DIRS
    if (own == 4 || own == 1 || own == 6) {
        char *find[] = {"find", "/home/log", "-maxdepth", "0", "-type", "d", "-perm", "0700", NULL, NULL};
        char *chmod[] = {"chmod", "700", "/home/log", NULL, NULL};
        char *ls[] = {"ls", "-d", "/home/log", NULL, NULL};
        char **args = own == 4 ? find : own == 1 ? chmod : ls;
        int count = own == 4 ? 8 : 3;
        check(count, args, empty, 17, 1);
        args[count] = "-print";
        check(count + 1, args, empty, 126, 0);
        args[count] = NULL;
        find[7] = "0755";
        chmod[1] = "755";
        check(count, args, empty, 17, 1);
        find[3] = "1";
        chmod[1] = "777";
        if (own == 6) {
            ls[1] = "-1";
#ifdef AEFD_RESCUE_SELECT
            check(count, args, empty, 17, 1);
            ls[2] = "/home/d/a";
#endif
            check(count, args, empty, 126, 0);
            ls[2] = "/home/log";
        }
        ls[1] = "-R";
        check(count, args, empty, 126, 0);
    }
#endif
#ifdef AEFD_RESCUE_MOVE
    if (own == 7) {
        char *move[] = {"mv", "/home/a/live", "/home/b/live", NULL};
        check(3, move, empty, 17, 1);
        move[2] = "/home/a/old";
        check(3, move, empty, 17, 1);
        move[2] = move[1];
        check(3, move, empty, 126, 0);
        move[2] = "/home/live";
        check(3, move, empty, 126, 0);
    }
#endif
    failed = 1; check(argc, argv, empty, 143, 1); failed = 0;
    role = 1; check(argc, argv, empty, 143, 1);
    puts("RESCUE_SET_ENTRY_PASS " AEFD_RESCUE_NAME);
}
