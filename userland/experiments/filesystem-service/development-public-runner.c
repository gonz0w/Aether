/* SPDX-License-Identifier: BSD-2-Clause */
#define _POSIX_C_SOURCE 200809L
#include "../command-runner/runner-parse.h"
#include <errno.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

int aether_public_exec(const char *, char *const[], char *const[]);

static int public_output(int fd, const char *text)
{
    size_t left = strlen(text);
    while (left) {
        ssize_t written = write(fd, text, left);
        if (written <= 0 || (size_t)written > left)
            return 1;
        text += written;
        left -= (size_t)written;
    }
    return 0;
}

static int public_diagnostic(const char *text, int status)
{
    return public_output(2, text) ? 1 : status;
}

static int public_name(const char *name)
{
    size_t size = strlen(name);
    return size && name[0] != '-' && name[0] != '.' && !strstr(name, "..") &&
           strspn(name, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ01"
                        "23456789_.-") == size;
}

/* args contains already decoded, NUL-free Zsh argument strings. Copy before
 * parsing and before fork so callers cannot replace a selected invocation. */
int aether_public_run(char **args)
{
    struct ar_startup startup = {.count = 1, .args = {"aether-run"}};
    struct ar_invocation invocation;
    if (!args)
        return 1;
    for (unsigned i = 0; args[i]; ++i) {
        size_t size = strnlen(args[i], AR_SLOT_SIZE);
        if (i == AR_STARTUP_ARGS - 1 || size == AR_SLOT_SIZE)
            return public_diagnostic(
                "aether-run: invalid invocation\nTry 'aether-run --help'.\n",
                64);
        memcpy(startup.args[startup.count++], args[i], size + 1);
    }
    enum ar_action action = ar_select(&startup, &invocation);
    if (action == AR_HELP)
        return public_output(
            1,
            "Run one home program with inherited I/O.\n\n"
            "Usage:\n"
            "  aether-run --help\n"
            "  aether-run --version\n"
            "  aether-run [--] COMMAND [ARG ...]\n\n"
            "Arguments:\n"
            "  COMMAND  Flat program name under /home\n"
            "  ARG      Up to three child arguments\n\n"
            "Options:\n"
            "  --help     Show this help\n"
            "  --version  Show the version\n"
            "  --         End runner option parsing\n\n"
            "Example:\n"
            "  aether-run app --decimal\n\n"
            "Limits:\n"
            "  Each argument is at most 31 bytes.\n"
            "  The compiler image supplies its fixed service environment.\n");
    if (action == AR_VERSION)
        return public_output(1, "aether-run 0.1 (experimental)\n");
    if (action == AR_USAGE)
        return public_diagnostic(
            "aether-run: invalid invocation\nTry 'aether-run --help'.\n", 64);
    if (action != AR_LAUNCH)
        return 1;
    if (!public_name(invocation.args[0]))
        return public_diagnostic("aether-run: command unavailable\n", 2);

    pid_t child = fork();
    if (child < 0)
        return public_diagnostic("aether-run: command startup failed\n",
                                 errno == EAGAIN || errno == ENOMEM ? 2 : 1);
    if (!child) {
        char *argv[AR_CHILD_ARGS + 2] = {"/bin/run"};
        for (unsigned i = 0; i < invocation.count; ++i)
            argv[i + 1] = invocation.args[i];
        char *environment[] = {"PATH=/pkg", "LC_ALL=C",  "HOME=/home",
                               "PWD=/home", "ROOT=/pkg", "TMPDIR=/home",
                               NULL};
        aether_public_exec("/bin/run", argv, environment);
        int error = errno;
        int rejected = error == ENOENT || error == ENOEXEC || error == EACCES ||
                       error == EPERM || error == EAGAIN || error == ENOMEM;
        _exit(public_diagnostic(rejected
                                    ? "aether-run: command unavailable\n"
                                    : "aether-run: command startup failed\n",
                                rejected ? 2 : 1));
    }
    int status = 0;
    /* An uncertain wait stays owned by the process service. Never launch again
     * or infer successful collection from a partial or unrelated observation.
     */
    if (waitpid(child, &status, 0) != child || !WIFEXITED(status) ||
        ((unsigned)status & ~0xff00u))
        return public_diagnostic("aether-run: command result unavailable\n", 1);
    return WEXITSTATUS(status);
}
