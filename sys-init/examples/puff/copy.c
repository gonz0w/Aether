/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdlib.h>
#include <unistd.h>

/* Copy one redirected source and check its expected length. */
int main(int argc, char **argv)
{
    char buf[4096];
    int left;
    ssize_t n;
    if (argc != 2 || (left = atoi(argv[1])) <= 0) return 2;
    while ((n = read(0, buf, sizeof buf)) > 0) {
        if (n > left) return 1;
        left -= n;
        for (ssize_t at = 0; at < n;) {
            ssize_t done = write(1, buf + at, n - at);
            if (done <= 0) return 1;
            at += done;
        }
    }
    return n < 0 || left != 0;
}
