/* SPDX-License-Identifier: BSD-2-Clause */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <errno.h>
#include <setjmp.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

static ssize_t mock_write(int, const void *, size_t);
static pid_t mock_fork(void);
static pid_t mock_waitpid(pid_t, int *, int);
static _Noreturn void mock_exit(int);
#define write mock_write
#define fork mock_fork
#define waitpid mock_waitpid
#define _exit mock_exit
#include "development-public-runner.c"
#undef write
#undef fork
#undef waitpid
#undef _exit

static char output[2][4096];
static size_t lengths[2], chunk;
static int write_fail, fork_error, exec_error, wait_error, wrong_wait,
    raw_status;
static unsigned forks, execs, waits;
static pid_t fork_result;
static char copied[6][32];
static char *mutate;
static jmp_buf child_exit;
static int exit_status;

static void reset(void)
{
    memset(output, 0, sizeof output);
    memset(lengths, 0, sizeof lengths);
    memset(copied, 0, sizeof copied);
    chunk = 4096;
    write_fail = fork_error = exec_error = wait_error = wrong_wait =
        raw_status = 0;
    forks = execs = waits = 0;
    fork_result = 101;
    mutate = NULL;
}
static ssize_t mock_write(int fd, const void *data, size_t size)
{
    assert(fd == 1 || fd == 2);
    if (write_fail) {
        errno = EIO;
        return -1;
    }
    if (size > chunk)
        size = chunk;
    assert(lengths[fd - 1] + size < sizeof output[0]);
    memcpy(output[fd - 1] + lengths[fd - 1], data, size);
    lengths[fd - 1] += size;
    return (ssize_t)size;
}
static pid_t mock_fork(void)
{
    ++forks;
    if (mutate)
        strcpy(mutate, "changed");
    errno = fork_error;
    return fork_result;
}
int aether_public_exec(const char *path, char *const argv[], char *const env[])
{
    ++execs;
    assert(!strcmp(path, "/bin/run"));
    unsigned count = 0;
    while (argv[count]) {
        assert(count < 5);
        strcpy(copied[count], argv[count]);
        ++count;
    }
    const char *expected[] = {"PATH=/pkg", "LC_ALL=C",  "HOME=/home",
                              "PWD=/home", "ROOT=/pkg", "TMPDIR=/home",
                              NULL};
    for (unsigned i = 0; i < 7; ++i)
        assert(expected[i] ? env[i] && !strcmp(env[i], expected[i]) : !env[i]);
    errno = exec_error;
    return -1;
}
static pid_t mock_waitpid(pid_t pid, int *status, int options)
{
    ++waits;
    assert(pid == 101 && options == 0);
    *status = raw_status;
    errno = wait_error;
    return wait_error ? -1 : wrong_wait ? 102 : pid;
}
static _Noreturn void mock_exit(int status)
{
    exit_status = status;
    longjmp(child_exit, 1);
}
static void local(void)
{
    reset();
    char *help[] = {"--help", NULL};
    chunk = 3;
    assert(aether_public_run(help) == 0 && !forks && !waits);
    assert(strstr(output[0], "aether-run [--] COMMAND [ARG ...]"));
    assert(!lengths[1]);
    reset();
    char *version[] = {"--version", NULL};
    assert(aether_public_run(version) == 0 && !forks);
    assert(!strcmp(output[0], "aether-run 0.1 (experimental)\n"));
    for (int i = 0; i < 2; ++i) {
        reset();
        write_fail = 1;
        assert(aether_public_run(i ? help : version) == 1 && !forks);
    }
}
static void rejected(void)
{
    char longarg[33];
    memset(longarg, 'x', 32);
    longarg[32] = 0;
    char *cases[][7] = {{NULL},
                        {"--bogus", NULL},
                        {"--", NULL},
                        {"", NULL},
                        {"../app", NULL},
                        {"app", "1", "2", "3", "4", NULL},
                        {"app", longarg, NULL}};
    for (unsigned i = 0; i < sizeof cases / sizeof cases[0]; ++i) {
        reset();
        assert(aether_public_run(cases[i]) == 64 && !forks && !lengths[0]);
        assert(!strcmp(
            output[1],
            "aether-run: invalid invocation\nTry 'aether-run --help'.\n"));
    }
    char *unavailable[][3] = {{"@sample", NULL},
                              {"--", "--read", NULL},
                              {"--", "--create", NULL},
                              {".hidden", NULL},
                              {"a..b", NULL}};
    for (unsigned i = 0; i < sizeof unavailable / sizeof unavailable[0]; ++i) {
        reset();
        assert(aether_public_run(unavailable[i]) == 2 && !forks && !lengths[0]);
        assert(!strcmp(output[1], "aether-run: command unavailable\n"));
    }
}
static void parent_results(void)
{
    char *args[] = {"app", "--help", "", "--create=x", NULL};
    /* Exhaust the two-byte wait record. Only a normal exit has a zero
     * low byte. A diagnostic distinguishes rejection from child exit 1. */
    for (int word = 0; word <= 0xffff; ++word) {
        reset();
        raw_status = word;
        int status = aether_public_run(args);
        assert(forks == 1 && waits == 1 && !execs && !lengths[0]);
        if (word % 256 == 0) {
            assert(status == word / 256 && !lengths[1]);
        } else {
            assert(status == 1);
            assert(
                !strcmp(output[1], "aether-run: command result unavailable\n"));
        }
    }
    for (int i = 0; i < 6; ++i) {
        reset();
        if (i == 0)
            wait_error = EINTR;
        if (i == 1)
            wrong_wait = 1;
        if (i == 2)
            raw_status = SIGTERM;
        if (i == 3)
            raw_status = (SIGSTOP << 8) | 0x7f;
        if (i == 4)
            raw_status = -1;
        if (i == 5)
            raw_status = 1 << 24;
        assert(aether_public_run(args) == 1 && forks == 1 && waits == 1);
        assert(!strcmp(output[1], "aether-run: command result unavailable\n"));
    }
    for (int i = 0; i < 3; ++i) {
        reset();
        fork_result = -1;
        fork_error = i == 0 ? EAGAIN : i == 1 ? ENOMEM : EIO;
        assert(aether_public_run(args) == (i < 2 ? 2 : 1));
        assert(forks == 1 && !execs && !waits);
    }
}
static void child_errors(void)
{
    const int errors[] = {ENOENT, ENOEXEC, EACCES, EPERM, EAGAIN, ENOMEM, EIO};
    for (unsigned i = 0; i < sizeof errors / sizeof errors[0]; ++i) {
        reset();
        fork_result = 0;
        exec_error = errors[i];
        char name[32] = "app";
        char *args[] = {"--", name, "--help", "", "--create=x", NULL};
        mutate = name;
        if (!setjmp(child_exit)) {
            (void)aether_public_run(args);
            assert(0);
        }
        assert(exit_status == (errors[i] == EIO ? 1 : 2));
        assert(forks == 1 && execs == 1 && waits == 0);
        assert(!strcmp(copied[0], "/bin/run") && !strcmp(copied[1], "app"));
        assert(!strcmp(copied[2], "--help") && !strcmp(copied[3], "") &&
               !strcmp(copied[4], "--create=x"));
        assert(!lengths[0] && lengths[1]);
    }
    reset();
    fork_result = 0;
    exec_error = ENOENT;
    write_fail = 1;
    char *args[] = {"app", NULL};
    if (!setjmp(child_exit)) {
        (void)aether_public_run(args);
        assert(0);
    }
    assert(exit_status == 1);
}
int main(void)
{
    local();
    rejected();
    parent_results();
    child_errors();
    puts("public runner frontend controls passed");
    return 0;
}
