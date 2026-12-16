/* SPDX-License-Identifier: BSD-2-Clause */
#include "stats.h"
#include <errno.h>
#include <string.h>
#include <unistd.h>

static int emit(int fd, const char *p, size_t remaining)
{
    while (remaining) {
        ssize_t n = write(fd, p, remaining);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0 || (size_t)n > remaining) return 1;
        p += n;
        remaining -= n;
    }
    return 0;
}

static int number(uint64_t value, char end)
{
    char out[21];
    unsigned at = sizeof out;
    out[--at] = end;
    do {
        out[--at] = '0' + value % 10;
        value /= 10;
    } while (value);
    return emit(STDOUT_FILENO, out + at, sizeof out - at);
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--help")) {
        const char help[] = "Usage: stats [-l|-w|-c|-L] < input\n"
            "Count lines, words, bytes and longest line width on standard input.\n"
            "Use -l for newlines, -w for words, -c for bytes or -L for maximum width.\n";
        return emit(STDOUT_FILENO, help, sizeof help - 1);
    }
    int option = 0;
    if (argc == 2 && argv[1][0] == '-' && argv[1][1] && !argv[1][2])
        option = argv[1][1];
    if (argc != 1 && (!option || !strchr("lwcL", option))) {
        const char usage[] = "Usage: stats [-l|-w|-c|-L] < input\n";
        emit(STDERR_FILENO, usage, sizeof usage - 1);
        return 64;
    }
    if (scan()) {
        const char error[] = "stats: cannot read standard input\n";
        emit(STDERR_FILENO, error, sizeof error - 1);
        return 1;
    }
    if (option == 'l') return number(lines, '\n');
    if (option == 'w') return number(words, '\n');
    if (option == 'c') return number(bytes, '\n');
    if (option == 'L') return number(longest, '\n');
    return number(lines, ' ') || number(words, ' ') ||
           number(bytes, ' ') || number(longest, '\n');
}
