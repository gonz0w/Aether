/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual Zsh wait body and receipt-matching branch with directed host leaves. */
#include <assert.h>
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <sys/types.h>
#include <sys/wait.h>
#define ERRFLAG_ERROR 1
#define ZSIG_TRAPPED 1
static int errflag, cmdoutval, use_cmdoutval, last_signal, sigtrapped[128];
static pid_t cmdoutpid;
struct execstack {
    pid_t cmdoutpid;
    int cmdoutval;
    struct execstack *next;
};
static struct execstack *exstack;
static unsigned suspends, kills, blocked, restores, unqueued;
static int mode, kill_errno;
static int queue_signal_level(void) { return 7; }
static void dont_queue_signals(void) {}
static void child_block(void) { blocked = 1; }
static void child_unblock(void) { blocked = 0; }
static void queue_traps(int wait_cmd) { (void)wait_cmd; }
static void unqueue_traps(void) { ++unqueued; }
static void restore_queue_signals(int q) { assert(q == 7); ++restores; }
static void get_usage(void) {}
static void collect(pid_t pid, int status)
{
    pid_t *procsubpid = &cmdoutpid;
    int *procsubval = &cmdoutval;
    struct execstack *es = exstack;
    int cont = 0;
#include "wait-collect.inc"
    (void)cont;
}
static int test_kill(pid_t pid, int sig)
{
    assert(pid > 0 && (sig == 0 || sig == SIGCONT));
    ++kills;
    errno = kill_errno;
    return kill_errno ? -1 : 0;
}
static void signal_suspend(int sig, int wait_cmd)
{
    assert(sig == SIGCHLD && blocked);
    blocked = 0;
    ++suspends;
    last_signal = SIGCHLD;
    errno = EINTR;
    if (mode == 1)
        collect(11, 0);
    else if (mode == 2)
        collect(11, 1 << 8);
    else if (mode == 3 && suspends == 2)
        collect(11, 0); /* First wake has no collected WNOHANG receipt. */
    else if (mode == 4) {
        if (suspends == 1)
            collect(22, 1 << 8);
        else
            collect(11, 0);
    } else if (mode == 5 && wait_cmd) {
        last_signal = SIGINT;
        sigtrapped[SIGINT] = ZSIG_TRAPPED;
    }
    if (suspends == 3)
        errflag |= ERRFLAG_ERROR;
}
#define kill test_kill
#include "wait-jobs.inc"
#undef kill
#ifdef TEST_UNPATCHED
static int aether_waitforsubstitution(pid_t pid) { return waitforpid(pid, 0); }
#endif
static void reset(void)
{
    errflag = use_cmdoutval = last_signal = 0;
    cmdoutpid = 11;
    cmdoutval = 99;
    exstack = NULL;
    suspends = kills = blocked = restores = unqueued = 0;
    mode = 0;
    kill_errno = ENOSYS;
    sigtrapped[SIGINT] = 0;
    errno = EDOM;
}
static void complete(int status, int early)
{
    reset();
    if (early)
        collect(11, status << 8);
    else
        mode = status ? 2 : 1;
    assert(aether_waitforsubstitution(11) == 0);
    assert(!cmdoutpid && cmdoutval == status && use_cmdoutval == 1);
    assert(suspends == (unsigned)!early && !kills && !errflag);
    assert(!blocked && restores == 1 && unqueued == 1);
    assert(errno == (early ? EDOM : EINTR));
}
int main(void)
{
    complete(0, 1);
    complete(1, 1);
    complete(0, 0);
    complete(1, 0);
    reset();
    mode = 3;
    assert(aether_waitforsubstitution(11) == 0);
    assert(suspends == 2 && !cmdoutpid && cmdoutval == 0 && !kills);
    reset();
    struct execstack saved = {.cmdoutpid = 22, .cmdoutval = 99};
    exstack = &saved;
    mode = 4;
    assert(aether_waitforsubstitution(11) == 0);
    assert(suspends == 2 && !cmdoutpid && cmdoutval == 0 && !kills);
    assert(!saved.cmdoutpid && saved.cmdoutval == 1);
    reset();
    assert(aether_waitforsubstitution(11) == 0);
    assert(suspends == 3 && cmdoutpid == 11 && cmdoutval == 99);
    assert(errflag == ERRFLAG_ERROR && !use_cmdoutval && !kills);
    assert(!blocked && restores == 1 && unqueued == 1);
    reset();
    cmdoutpid = 22;
    assert(aether_waitforsubstitution(11) == 0);
    assert(errflag == ERRFLAG_ERROR && errno == ECHILD);
    assert(cmdoutpid == 22 && cmdoutval == 99 && !suspends && !kills);
    assert(!blocked && restores == 1 && unqueued == 1);
    reset();
    errflag = ERRFLAG_ERROR;
    assert(aether_waitforsubstitution(11) == 0);
    assert(cmdoutpid == 11 && cmdoutval == 99 && !suspends && !kills);
    assert(!blocked && restores == 1 && unqueued == 1);
    reset();
    cmdoutpid = 0;
    kill_errno = ESRCH;
    assert(waitforpid(44, 0) == 0);
    assert(kills == 1 && !suspends && errno == ESRCH);
    reset();
    assert(waitforpid(44, 0) == 0);
    assert(kills == 5 && suspends == 3 && errflag == ERRFLAG_ERROR);
    assert(cmdoutpid == 11 && cmdoutval == 99);
    reset();
    kill_errno = 0;
    mode = 5;
    assert(waitforpid(44, 1) == 128 + SIGINT);
    assert(kills == 1 && suspends == 1 && restores == 1);
    puts("ACTUAL_ZSH_SUBSTITUTION_WAIT_PASS");
}
