/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdio.h>
#include <string.h>
#include "inc/lines.h"

int main(int argc, char **argv)
{
    unsigned n = 0;
    int c;
    if (argc == 2 && !strcmp(argv[1], "-c")) {
        while (getchar() != EOF) ++n;
        return ferror(stdin) || printf("%u\n", n) < 0 || fflush(stdout);
    }
    if (argc != 1) return 64;
    while ((c = getchar()) != EOF) {
        if (c != '\n') ++n;
        else {
            if (count(n)) return 1;
            n = 0;
        }
    }
    return ferror(stdin) || (n && count(n)) || report();
}
