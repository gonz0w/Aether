/* SPDX-License-Identifier: BSD-2-Clause */
#include "stats.h"
#include "tabs.h"
#include <errno.h>
#include <unistd.h>

uint64_t lines, words, bytes, longest;
static unsigned char buffer[8192];
static int at_start = 1;

/* Count ASCII words and measure lines with fixed tab stops. */
int scan(void)
{
    uint64_t column = 0;
    for (;;) {
        ssize_t n = read(STDIN_FILENO, buffer, sizeof buffer);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) return 1;
        if (!n) return 0;
        bytes += n;
        for (ssize_t i = 0; i < n; ++i) {
            unsigned c = buffer[i];
            int space = c == ' ' || (c >= '\t' && c <= '\r');
            if (!space && at_start) ++words;
            at_start = space;
            if (c == '\n') ++lines;
            if (c == '\n' || c == '\r') column = 0;
            else if (c == '\t') column += TAB_WIDTH - column % TAB_WIDTH;
            else if (c >= 32 && c < 127) ++column;
            if (column > longest) longest = column;
        }
    }
}
