/* SPDX-License-Identifier: BSD-2-Clause */
/* One host process per adapter. Pipes carry synchronous requests only. */
#define _GNU_SOURCE
#include "fd-fork-stage.h"
#include <assert.h>
#include <signal.h>
#include <stdio.h>
#include <sys/time.h>

int live_adapter_step(int, int);
static volatile sig_atomic_t alarm_seen;
static void interrupt(int sig) { alarm_seen = sig; }

void terminal_frame(const unsigned char *request, unsigned char *reply)
{
    assert(putchar('>') != EOF && fwrite(request, 1, 32, stdout) == 32);
    assert(fflush(stdout) == 0 && fread(reply, 1, 32, stdin) == 32);
}

int main(void)
{
    struct aefd_fork *stage = aefd_shell_fork_context();
    stage->boot.phase = 2;
    stage->boot.context.state = stage->boot.context.client.live = 1;
    struct sigaction action = {.sa_handler = interrupt, .sa_flags = SA_RESTART};
    assert(!sigemptyset(&action.sa_mask) && !sigaction(SIGALRM, &action, NULL));
    int role = getchar();
    assert(role == 'X' || role == 'M');
    for (;;) {
        int step = getchar();
        if (step == EOF) return 1;
        if (step == '.') return 0;
        if (step == 'I') {
            /* Repeat until a real nanosleep is interrupted. Pipe reads restart. */
            struct itimerval timer = {{0, 2000}, {0, 2000}};
            alarm_seen = 0;
            assert(!setitimer(ITIMER_REAL, &timer, NULL));
        }
        int result = live_adapter_step(role == 'M', step);
        if (step == 'I') {
            struct itimerval off = {0};
            assert(!setitimer(ITIMER_REAL, &off, NULL) && alarm_seen == SIGALRM);
        }
        if (result) {
            fprintf(stderr, "%c phase %c failed at line %d\n", role, step, result);
            return 2;
        }
        assert(putchar('+') != EOF && fflush(stdout) == 0);
    }
}
